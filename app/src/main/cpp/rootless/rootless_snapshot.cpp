#include "rootless_snapshot.h"
#include "../utils/vine_utils.h"
#include "../../../../../tawcroot/include/owners_table.h"

#include <cerrno>
#include <cstring>
#include <fcntl.h>
#include <filesystem>
#include <fstream>
#include <map>
#include <stdexcept>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <unistd.h>
#include <vector>

namespace vine::rootless {
namespace {
namespace fs = std::filesystem;

void require(bool ok, const char* error) {
    if (!ok) throw std::runtime_error(error);
}

// The ownership table is keyed by physical inode, so both snapshot and
// restore must rebuild it. Look up old keys before copying individual files.
struct Owners {
    tawcroot_owners_header header{};
    std::vector<tawcroot_owner_slot> entries = std::vector<tawcroot_owner_slot>(TAWCROOT_OWNERS_SLOTS);

    tawcroot_owner_slot& find(const struct stat& st) {
        uint32_t i = tawcroot_owners_hash(st.st_dev, st.st_ino);
        for (size_t n = 0; n < entries.size(); ++n, i = (i + 1) % entries.size()) {
            auto& e = entries[i];
            if (!e.ino || (e.dev == st.st_dev && e.ino == st.st_ino)) return e;
        }
        throw std::runtime_error("Ownership table full");
    }

    void load(const fs::path& file) {
        require(fs::is_regular_file(fs::symlink_status(file)), "Missing ownership table");
        std::ifstream in(file, std::ios::binary);
        in.read(reinterpret_cast<char*>(&header), sizeof header);
        in.read(reinterpret_cast<char*>(entries.data()), entries.size() * sizeof(entries[0]));
        require(in.good() && header.magic == TAWCROOT_OWNERS_MAGIC && header.version == TAWCROOT_OWNERS_VERSION &&
                header.slots == entries.size(), "Invalid ownership table");
    }

    void save(const fs::path& file) {
        header.magic = TAWCROOT_OWNERS_MAGIC;
        header.version = TAWCROOT_OWNERS_VERSION;
        header.slots = entries.size();
        std::ofstream out(file, std::ios::binary);
        out.write(reinterpret_cast<const char*>(&header), sizeof header);
        out.write(reinterpret_cast<const char*>(entries.data()), entries.size() * sizeof(entries[0]));
        out.close();
        require(out.good(), "Could not write ownership table");
    }
};

struct Copier {
    Owners oldOwners, newOwners;
    std::map<std::pair<dev_t, ino_t>, fs::path> links;
    uint64_t bytes = 0, allocated = 0;

    void copy(const fs::path& src, const fs::path& dst) {
        struct stat before{}, after{};
        require(lstat(src.c_str(), &before) == 0, "Cannot read guest file");
        if (S_ISDIR(before.st_mode)) {
            require(fs::create_directory(dst), "Cannot create directory");
            for (const auto& item : fs::directory_iterator(src))
                copy(item.path(), dst / item.path().filename());
        } else if (S_ISLNK(before.st_mode)) {
            fs::copy_symlink(src, dst);
        } else if (S_ISREG(before.st_mode)) {
            if (before.st_nlink > 1) {
                auto link = links.emplace(std::make_pair(before.st_dev, before.st_ino), dst);
                if (!link.second) {
                    fs::create_hard_link(link.first->second, dst);
                    return;
                }
            }
            if (before.st_size > 1024 * 1024 && before.st_blocks * 512 < before.st_size) {
                require(copy_file_sparse(src.string(), dst.string()), "Could not copy sparse file");
            } else {
                require(fs::copy_file(src, dst), "Could not copy guest file");
            }
        } else if (S_ISFIFO(before.st_mode)) {
            require(mkfifo(dst.c_str(), 0600) == 0, "Cannot recreate FIFO");
        } else if (S_ISSOCK(before.st_mode)) {
            return; // Session sockets are recreated at boot.
        } else {
            throw std::runtime_error("Unsupported guest file type");
        }
        if (!S_ISLNK(before.st_mode))
            require(chmod(dst.c_str(), before.st_mode & 0777) == 0, "Cannot set guest file mode");
        const timespec times[] = {before.st_atim, before.st_mtim};
        require(utimensat(AT_FDCWD, dst.c_str(), times, AT_SYMLINK_NOFOLLOW) == 0, "Cannot set guest timestamps");
        require(lstat(dst.c_str(), &after) == 0, "Cannot stat copied file");
        bytes += after.st_size;
        allocated += after.st_blocks * 512;
        const auto& original = oldOwners.find(before);
        if (original.ino) {
            newOwners.find(after) = {after.st_dev, after.st_ino, original.ids};
            ++newOwners.header.used;
        }
    }

    void clone(const fs::path& src, const fs::path& stage) {
        require(fs::is_directory(fs::symlink_status(src)), "Missing source directory");
        for (const auto* dir : {"rootfs", "data", "tawcroot"})
            require(fs::is_directory(fs::symlink_status(src / dir)), "Boot the instance before saving a snapshot");
        require(fs::is_regular_file(fs::symlink_status(src / "rootfs.stamp")), "Missing ROM stamp");
        oldOwners.load(src / "tawcroot/owners");
        require(fs::create_directory(stage), "Cannot create staging directory");
        copy(src / "rootfs", stage / "rootfs");
        copy(src / "data", stage / "data");
        fs::copy_file(src / "rootfs.stamp", stage / "rootfs.stamp");
        fs::create_directory(stage / "tawcroot");
        newOwners.save(stage / "tawcroot/owners");
    }
};

bool realDir(const fs::path& path) {
    return fs::is_directory(fs::symlink_status(path));
}
} // namespace

bool snapshot_command(const std::string& instance, const std::string& command,
                      const std::string& name, std::string& result) {
    const fs::path base(instance), work = base / "rootless", store = base / "slot-snapshots";
    const auto stage = base / ".snapshot-stage", snapshot = store / name;
    try {
        require(realDir(base), "Slot instance missing");
        if (!realDir(store)) {
            if (command == "snapshots") return true;
            require(command == "snapshot" && fs::create_directory(store), "Snapshot directory missing");
        }
        if (command == "snapshots") {
            for (const auto& d : fs::directory_iterator(store)) {
                const auto key = d.path().filename().string();
                if (key.size() > 48 || key.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_.")
                    != std::string::npos || !realDir(d.path())) continue;
                const auto meta = d.path() / "sizes";
                if (!fs::is_regular_file(fs::symlink_status(meta))) continue;
                uint64_t size, used;
                struct stat st{};
                if (std::ifstream(meta) >> size >> used && stat(meta.c_str(), &st) == 0)
                    result += key + "\t" + std::to_string(size) + "\t" + std::to_string(used) + "\t" +
                              std::to_string(st.st_mtime) + "\n";
            }
            return true;
        }
        if (command == "delete_snapshot") {
            require(realDir(snapshot) && remove_recursive(snapshot.string()), "Could not delete snapshot");
            return true;
        }
        const bool restore = command == "restore";
        if (restore) {
            require(realDir(work) && realDir(snapshot), "Missing instance or snapshot");
            for (const auto& dir : {work, snapshot})
                require(fs::is_regular_file(fs::symlink_status(dir / "rootfs.stamp")), "Missing ROM stamp");
            const auto stamp = read_file((work / "rootfs.stamp").string());
            require(stamp && stamp == read_file((snapshot / "rootfs.stamp").string()), "Snapshot ROM does not match");
        } else {
            require(!fs::exists(fs::symlink_status(snapshot)), "Snapshot already exists");
        }
        require(remove_recursive(stage.string()), "Cannot clear previous staging directory");
        try {
            Copier copier;
            copier.clone(restore ? snapshot : work, stage);
            if (restore) {
                // No interval without a working tree, even if the helper dies.
                constexpr unsigned exchange = 2;
                require(syscall(__NR_renameat2, AT_FDCWD, stage.c_str(), AT_FDCWD, work.c_str(), exchange) == 0,
                        "Atomic restore unavailable on this filesystem");
                remove_recursive(stage.string());
            } else {
                require(write_file((stage / "sizes").string(), std::to_string(copier.bytes) + " " +
                                   std::to_string(copier.allocated + TAWCROOT_OWNERS_BYTES)), "Cannot save snapshot sizes");
                fs::rename(stage, snapshot);
            }
        } catch (...) {
            remove_recursive(stage.string());
            throw;
        }
        return true;
    } catch (const std::exception& e) {
        result = e.what();
        return false;
    }
}
} // namespace vine::rootless
