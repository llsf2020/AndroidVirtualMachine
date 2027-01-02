# Sourced from a Soong command. The shell keeps the lock until the command ends.
# Soong uses /bin/sh. Gate Java, Rust and linker work under memory pressure.
avm_guard_java() {
    local group=${1:-/sys/fs/cgroup} limit swap key value rest anon=0 mode=-s
    if [ -r "$group/memory.max" ] && [ -r "$group/memory.stat" ]; then
        read -r limit < "$group/memory.max" || limit=max
        while read -r key value rest; do
            if [ "$key" = anon ]; then anon=$value; break; fi
        done < "$group/memory.stat"
        swap=0
        if [ -r "$group/memory.swap.current" ]; then
            read -r swap < "$group/memory.swap.current" || swap=0
        fi
        case "$limit" in
            ''|*[!0-9]*) ;;
            *) if [ "$((anon * 100))" -ge "$((limit * 75))" ]; then mode=-x; fi ;;
        esac
        if [ -f /aosp/serialize-heavy ] || [ "$swap" -ge 2147483648 ]; then mode=-x; fi
    fi
    exec 9>>/tmp/avm-java.lock || return 1
    /usr/bin/flock "$mode" 9 || return 1
    # Leave each tool's explicit heap limit intact. Bound JVM worker overhead.
    export JAVA_TOOL_OPTIONS="${JAVA_TOOL_OPTIONS:-} -XX:ActiveProcessorCount=2 -XX:ReservedCodeCacheSize=128m"
}
avm_guard_java /sys/fs/cgroup
