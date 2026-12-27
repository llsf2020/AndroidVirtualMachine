#pragma once

#include <string>

namespace vine::rootless {
// Called by the slot's single-threaded helper with a validated instance and snapshot name.
bool snapshot_command(const std::string& instance, const std::string& command,
                      const std::string& name, std::string& result);
}
