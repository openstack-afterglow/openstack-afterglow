"""Guest-side setup of an external or linked resident's management login."""

import shlex

# cloud-init runs this after creating the dedicated account, while its home is still the original one.
CLOUD_HOME_NOTE = r"""set -euo pipefail
umask 077
account=$1
[[ $account =~ ^[a-z_][a-z0-9_-]{0,31}$ ]]
IFS=: read -r _ _ uid _ gecos home _ < <(getent passwd "$account")
[[ $gecos == 'Afterglow GPU reservation' && $home == "/home/$account" && -d $home && ! -L $home ]]
[[ $(stat -c %u -- "$home") == "$uid" ]]
base=/var/lib/afterglow-management
if [[ ! -e $base && ! -L $base ]]; then mkdir -m 0700 -- "$base"; fi
[[ ! -L $base && -d $base && $(stat -c '%u:%a' -- "$base") == 0:700 ]]
if [[ ! -e $base/$account.home && ! -L $base/$account.home ]]; then
    (set -o noclobber; stat -c '%d:%i' -- "$home" > "$base/$account.home")
fi
"""

_SETUP = r"""set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
umask 077
account=$1 key=$2
[[ $account =~ ^[a-z_][a-z0-9_-]{0,31}$ ]]
state=/var/lib/afterglow-management
if [[ ! -e $state && ! -L $state ]]; then mkdir -m 0700 -- "$state"; fi
[[ ! -L $state && -d $state && $(stat -c '%u:%a' -- "$state") == 0:700 ]]
exec 9>>"$state/lock"
flock -x 9
note=$state/$account rule=/etc/sudoers.d/afterglow-$account
rule_text="$account ALL=(ALL) NOPASSWD:ALL"
if [[ ! -e $note ]]; then
    if getent passwd "$account" >/dev/null; then
        printf 'existing\n' > "$note"
    else
        token=afterglow-$(cat /proc/sys/kernel/random/uuid)
        printf '%s\n' "$token" > "$note"
    fi
fi
if ! getent passwd "$account" >/dev/null; then
    token=$(<"$note")
    [[ $token =~ ^afterglow-[a-f0-9-]{36}$ ]]
    home=$(useradd -D | sed -n 's/^HOME=//p')/$account
    [[ ! -e $home && ! -L $home ]]
    useradd --create-home --home-dir "$home" --comment "$token" --shell /bin/bash -- "$account"
    stat -c '%d:%i' -- "$home" > "$note.home"
fi
home=$(getent passwd "$account" | cut -d: -f6)
# Read and write below an existing user's home only with that user's privileges.
keyop() { runuser -u "$account" -- /bin/bash -euc '
    umask 077
    cd -- "$1"
    [[ ! -L .ssh && ! -L .ssh/authorized_keys ]]
    case "$2" in
        before)
            if [[ ! -d .ssh ]]; then echo nossh; elif [[ ! -e .ssh/authorized_keys ]]; then echo nokeys
            else echo keys; fi ;;
        read) cat -- .ssh/authorized_keys ;;
        write)
            mkdir -p -m 0700 -- .ssh
            if grep -qxF -- "$3" .ssh/authorized_keys 2>/dev/null; then exit 0; fi
            if [[ -s .ssh/authorized_keys && $(tail -c 1 -- .ssh/authorized_keys | wc -l) == 0 ]]; then
                printf "\n" >> .ssh/authorized_keys
            fi
            printf "%s\n" "$3" >> .ssh/authorized_keys ;;
    esac
' bash "$home" "$1" "$key"; }
if [[ ! -e $note.key && ! -e $note.key-kept ]]; then
    before=$(keyop before)
    if [[ $before == keys ]]; then
        keyop read > "$note.keys"
    else
        touch -- "$note.$before" "$note.nokeys"
    fi
    blob=$(cut -d' ' -f2 <<< "$key")
    if [[ -f $note.keys ]] && awk -v key="$blob" '{for(i=2;i<=NF;i++) if ($i==key) found=1} END {exit !found}' "$note.keys"; then
        touch -- "$note.key-kept"
    else
        printf '%s\n' "$key" > "$note.key"
    fi
fi
if [[ -f $note.key ]]; then
    [[ $(<"$note.key") == "$key" ]]
    keyop write
fi
if [[ -e $rule || -L $rule ]]; then
    [[ ! -L $rule && -f $rule && $(<"$rule") == "$rule_text" ]]
else
    printf '%s\n' "$rule_text" > "$note.sudo"
    install -o root -g root -m 0440 -- "$note.sudo" "$rule"
fi
visudo -cf "$rule"
"""


def setup_command(account: str, public_key: str) -> str:
    return shlex.join(["sudo", "bash", "-c", _SETUP, "bash", account, public_key])
