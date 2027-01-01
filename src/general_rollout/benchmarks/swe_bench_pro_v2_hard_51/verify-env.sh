# The harness uses GNU setsid --wait and timeout --kill-after.
# Only adapt BusyBox applets in a fresh, isolated verification guest.
set -eu
if test -f /etc/alpine-release && test -x /bin/busybox; then
  mkdir -p /usr/local/bin
  if test "$(readlink -f "$(command -v setsid)")" = /bin/busybox; then
    test ! -e /usr/local/bin/setsid
    cat >/usr/local/bin/setsid <<'EOF'
#!/bin/sh
if test "${1:-}" != --wait; then exec /bin/busybox setsid "$@"; fi
shift
# A child of this non-interactive shell is not the process group leader.
# setsid can exec the command in its own session without detaching from wait.
/bin/busybox setsid "$@" <&0 &
child=$!
wait "$child"
EOF
    chmod 755 /usr/local/bin/setsid
  fi
  if test "$(readlink -f "$(command -v timeout)")" = /bin/busybox; then
    test ! -e /usr/local/bin/timeout
    cat >/usr/local/bin/timeout <<'EOF'
#!/bin/sh
case "${1:-}" in
  --kill-after=*) grace=${1#*=}; shift; exec /bin/busybox timeout -k "$grace" "$@" ;;
  *) exec /bin/busybox timeout "$@" ;;
esac
EOF
    chmod 755 /usr/local/bin/timeout
  fi
  hash -r
  rc=0
  setsid --wait timeout --kill-after=5 10 sh -c 'exit 7' || rc=$?
  test "$rc" = 7
fi
