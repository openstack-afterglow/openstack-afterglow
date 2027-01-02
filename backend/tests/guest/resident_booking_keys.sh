#!/bin/bash
# Grants a booking with several keys to a real sshd and logs in with each of them. Root in a disposable container.
# $1 = the access script. Only systemctl is replaced: there is no systemd here, a reload is the same signal to sshd.
set -uo pipefail
script=$(cat "$1")
failed=0
A=77badba3-a55d-4209-9055-e5ca55605a81
later=20990101000000Z
mkdir -p /w /run/sshd
cat > /usr/bin/systemctl <<'STUB'
#!/bin/bash
case " $* " in
*" reload "*) kill -HUP "$(cat /run/sshd.pid)" && sleep 0.5 ;;
esac
STUB
cat > /usr/bin/nvidia-smi <<'STUB'
#!/bin/sh
for i in 0 1 2; do echo "$i, GPU-0000000$i-1111-2222-3333-00000000000$i, [N/A]"; done
STUB
chmod 755 /usr/bin/systemctl /usr/bin/nvidia-smi
ssh-keygen -A >/dev/null
/usr/sbin/sshd -E /w/sshd.log

check() { # name, command...
    local name=$1
    shift
    if "$@" >/w/log 2>&1; then echo "ok   $name"; else echo "FAIL $name"; tail -n 5 /w/log /w/sshd.log; failed=1; fi
}
not() { ! "$@"; }
login() {
    ssh -F none -o BatchMode=yes -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR \
        -o ConnectTimeout=5 -o IdentitiesOnly=yes -i "/w/$1" alice@127.0.0.1 true </dev/null
}
grant() { # expiry, keys...
    local expires=$1
    shift
    for key; do cat "/w/$key.pub"; done | /bin/bash -c "$script" bash grant alice "$A" "$expires" 0,2
}
revoke() { /bin/bash -c "$script" bash revoke alice "$A" "" </dev/null; }

ssh-keygen -q -t ed25519 -N '' -C '' -f /w/laptop
ssh-keygen -q -t rsa -b 4096 -N '' -C '' -f /w/desktop
ssh-keygen -q -t ecdsa -b 256 -N '' -C '' -f /w/tablet
ssh-keygen -q -t ed25519 -N '' -C '' -f /w/stranger
sed -i 's/ *$//' /w/*.pub

check "a grant without a key is refused" not grant "$later"
check "grant three keys" grant "$later" laptop desktop tablet
for key in laptop desktop tablet; do check "$key logs in" login "$key"; done
check "another key does not" not login stranger
check "the same grant again" grant "$later" laptop desktop tablet
check "a grant with other keys replaces them" grant "$later" tablet
check "the remaining key logs in" login tablet
check "a removed key does not" not login laptop
check "withdraw, as an end only moves to later" revoke
check "a grant that has ended" grant 20200101000000Z laptop desktop tablet
for key in laptop desktop tablet; do check "$key is refused after the end" not login "$key"; done
check "grant again" grant "$later" laptop desktop tablet
check "the last of three keys logs in" login tablet
check "revoke" revoke
for key in laptop desktop tablet; do check "$key is refused after the withdrawal" not login "$key"; done

[ "$failed" = 0 ] && echo ALL-OK
exit "$failed"
