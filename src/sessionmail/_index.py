"""Which notmuch index a call reads: one switch, one resolver.

PROPOSED, not ratified: OpenSpec change `store-index`, `specs/package/spec.md`.

`SESSIONMAIL_INDEX` picks the index:

- unset, empty or `host`: the host's own profile, `sessionkit` by default
  (below). A notmuch config that is not sessionmail's, `~/.notmuch-config`
  included, is never read: it may be a stranger's own mail.
- `store`: the store's profile (below).
- `root`: the store root's index (below).
- anything else: refused, naming the value.

Root mode is for the `memory` verbs alone (`memory_env`). It asks
`atom root --notmuch-config`: exit 0 prints the profile file to read, exit 3
means no root is set and the call reads host, and anything else (exits 1 and 2,
atom's own crash and usage codes, a timeout, `atom` missing) is a refusal,
never the host index. `memory_env`
turns the switch on when it is unset and `atom root` does anything but exit 3,
or `atom` is missing while `$ATOMSTORE_ROOT` is not empty; a switch the caller
set always wins. So a root set only in atomnote's config, with `atom` missing,
reads host unseen.

Either way the profile is one FILE, resolved here, passed as
`--config=<file>` on every call, with `NOTMUCH_CONFIG`, `NOTMUCH_DATABASE`
and `NOTMUCH_PROFILE` dropped from the child's environment. An inherited
`NOTMUCH_CONFIG` beats a profile (E3), and an inherited `NOTMUCH_DATABASE`
beats `--config`, for reads and for `notmuch new`, which then rewrites the
database it names (E14). Dropping all three makes the resolved file the only
one possible.

Host mode's profile NAME is `$SESSIONMAIL_NOTMUCH_PROFILE` when set and not
empty, else the `notmuch.profile` key in mail.json, else `sessionkit`
(`_settings.setting`, the one reader). notmuch's own variables never choose
it: a stranger may export `NOTMUCH_PROFILE` or `NOTMUCH_CONFIG` for their
own mail. The FILE is host mode's own (`host_profile_file`), and an old
file wins while it is real (the kit's rule for a leaf that moved):

1. `$XDG_CONFIG_HOME/notmuch/<name>/config`, when it is a file;
2. else `~/.notmuch-config.<name>`, when it is a file;
3. else the kit's own, `~/.sessionkit/mail/settings/notmuch/<name>/config`
   (`kit_profile_config`, off HOME only, never XDG_CONFIG_HOME).

"Real" (rules 1-2) is a file, symlinks followed, that is not the same file
as the kit's (`os.path.samefile`): a move that leaves a link at the old path
hands over to the new one. Old and new both real: old is read, new never
(stranded, never merged). Nothing is moved, copied or migrated. No file is
a refusal naming the profile and the three paths tried; `message setup`
writes the kit's path, so a fresh host has nothing under `~/.config/notmuch`
or `~/.notmuch-config.*`. Store mode below keeps notmuch's own order.

Store mode resolves the profile in this order:

1. `NOTMUCH_PROFILE=<p>`. The file is `$XDG_CONFIG_HOME/notmuch/<p>/config`
   if it exists, else `~/.notmuch-config.<p>`: notmuch's own order (E19a),
   so this module and the seat's raw `notmuch` read the same file. An EMPTY
   `NOTMUCH_PROFILE` is refused by name: notmuch fails every call under it,
   even with `~/.notmuch-config` present (E19b).
2. Otherwise the seat's store: the seat's address (`_seat.resolve`), its
   `+extension` stripped, its box (`_maildir.resolve_box`), then that box or
   its nearest ancestor holding `_boxes.STORE_MARKER`, below the agents root.
   That directory's name is `<p>`, found as in step 1. The box itself counts:
   a store-level seat's box IS the store directory.

The file must EXIST, checked with a file test. It is never probed with
`notmuch config get`, which exits 0 on a missing profile (E5). No profile
means a refusal that names what was tried; nothing ever falls back to the
host index (nothing is shared by default; it fails closed).

Callers take `argv` and `child_env` for a notmuch
child, and `oracle_env` for a script that calls bare `notmuch`.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

# A module reference, not a name: `_notmuch` imports this module, so the
# exception is looked up when a refusal is raised, never at import.
from . import _notmuch

VAR = "SESSIONMAIL_INDEX"
HOST = "host"
STORE = "store"
ROOT = "root"
MODES = (HOST, STORE, ROOT)

#: What root mode asks, and where a root may be named in the environment.
ROOT_ASK = ("atom", "root", "--notmuch-config")
ROOT_VAR = "ATOMSTORE_ROOT"
ROOT_TIMEOUT = 10
#: atom root's own answer for no root; 1 and 2 are atom's crash and usage
#: codes, so they refuse.
NO_ROOT_EXIT = 3

PROFILE_VAR = "NOTMUCH_PROFILE"

#: Host mode's profile when nothing names another: the kit's own, never a
#: stranger's default config.
SESSIONKIT_PROFILE = "sessionkit"
#: The variable that names host mode's profile, beating the file's
#: `notmuch.profile`. notmuch's own `NOTMUCH_PROFILE` never does.
PROFILE_KEY_VAR = "SESSIONMAIL_NOTMUCH_PROFILE"
#: Never inherited by a store-mode child (E3, E14). The profile var is
#: dropped too: it loses to `--config` anyway, and no child may fall back
#: to it.
SCRUBBED = ("NOTMUCH_CONFIG", "NOTMUCH_DATABASE", PROFILE_VAR)

#: The words every store-mode refusal ends on, so a reader can tell the
#: refusal from a missing message (SC3).
REFUSES_HOST = f"{VAR}={STORE} refuses the host index"


@dataclass(frozen=True)
class Resolved:
    """What a notmuch call reads. `config` is the profile file, None only
    when `refusal` is non-empty: then nothing may be read."""

    mode: str
    config: Path | None = None
    #: The profile name and how it was found, for a reader's diagnostics.
    profile: str = ""
    via: str = ""
    refusal: str = ""
    #: Every path and step looked at, in order (the refusal quotes them).
    tried: tuple[str, ...] = field(default=())

    @property
    def refused(self) -> bool:
        return bool(self.refusal)

    @property
    def host(self) -> bool:
        return self.mode == HOST and not self.refused


def mode(env: dict[str, str] | None = None) -> str:
    """The switch's raw value, `host` when unset or empty."""
    env = os.environ if env is None else env
    return env.get(VAR) or HOST


def _home(env: dict[str, str]) -> Path:
    home = env.get("HOME")
    return Path(home) if home else Path.home()


def candidates(profile: str, env: dict[str, str] | None = None) -> tuple[Path, Path]:
    """(XDG file, dot file) for PROFILE, in the order notmuch reads them
    (E19a). `$XDG_CONFIG_HOME` unset or empty is `~/.config`."""
    env = os.environ if env is None else env
    home = _home(env)
    xdg = Path(env.get("XDG_CONFIG_HOME") or home / ".config")
    return xdg / "notmuch" / profile / "config", home / f".notmuch-config.{profile}"


def kit_profiles(env: dict[str, str] | None = None) -> Path:
    """`$HOME/.sessionkit/mail/settings/notmuch`: the folder holding host
    mode's kit profiles, one `<profile>/config` each, under the kit's
    settings folder (`_settings.DIR`). HOME only, read from ENV at call
    time, the way every kit path is: XDG_CONFIG_HOME never moves it."""
    env = os.environ if env is None else env
    from . import _settings          # here, not at import: _settings is the higher layer
    return _settings._home(env) / _settings.DIR / "notmuch"


def kit_profile_config(profile: str = SESSIONKIT_PROFILE,
                       env: dict[str, str] | None = None) -> Path:
    """`$HOME/.sessionkit/mail/settings/notmuch/<profile>/config`: host
    mode's NEW profile path (`kit_profiles`), where `message setup` writes
    a profile when no old one is real."""
    return kit_profiles(env) / profile / "config"


def _same(a: Path, b: Path) -> bool:
    """A and B are one file, symlinks followed (`[ A -ef B ]`)."""
    try:
        return os.path.samefile(a, b)
    except (OSError, ValueError):
        return False


def host_profile_file(profile: str, env: dict[str, str] | None = None
                      ) -> tuple[Path | None, tuple[str, ...]]:
    """(host mode's file for PROFILE, the paths tried): an old file while it
    is real (the XDG file, then the dot file: a file, symlinks followed,
    that is not the kit's file), else the kit's file when it is one, else
    None. HOST mode only: store mode keeps `profile_file`, notmuch's own
    order. A file test, never `notmuch config get` (E5)."""
    new = kit_profile_config(profile, env)
    tried: list[str] = []
    for old in candidates(profile, env):
        if os.path.isfile(old) and not _same(old, new):
            return old, tuple(tried)
        tried.append(str(old))
    if os.path.isfile(new):
        return new, tuple(tried)
    tried.append(str(new))
    return None, tuple(tried)


def profile_config(profile: str = SESSIONKIT_PROFILE, env: dict[str, str] | None = None
                   ) -> Path:
    """Host mode's profile path, to READ and to WRITE: the file
    `host_profile_file` finds (an old one while it is real), else the
    kit's, `kit_profile_config`, where `message setup` writes a new one.
    HOME and XDG_CONFIG_HOME are read from ENV (default `os.environ`) at
    call time."""
    found, _tried = host_profile_file(profile, env)
    return found if found is not None else kit_profile_config(profile, env)


def profile_file(profile: str, env: dict[str, str] | None = None
                 ) -> tuple[Path | None, tuple[str, ...]]:
    """(the file PROFILE names, the paths tried), in notmuch's own order
    (`candidates`): STORE mode's lookup, and store-index's. The file is
    None when neither exists. A file test, never `notmuch config get` (E5)."""
    tried: list[str] = []
    for path in candidates(profile, env):
        if path.is_file():
            return path, tuple(tried)
        tried.append(str(path))
    return None, tuple(tried)


#: The seat's store, once per process: `resolve_box` may read the postfix
#: map, 14-16 ms (MEASURED). Keyed on everything the
#: answer depends on. Only a found store is kept, so a box born later is
#: still found.
_STORES: dict[tuple[str, str], tuple[str, str]] = {}


def clear_cache() -> None:
    _STORES.clear()


def seat_store(env: dict[str, str] | None = None) -> tuple[str, str, tuple[str, ...]]:
    """(store name, how it was found, what was tried) for this seat. The name
    is "" when the seat has no store: no identity, no box, or no marker at or
    above its box below the agents root."""
    env = os.environ if env is None else env
    # Read, never edited here. Imported here, not at the top:
    # _maildir and _seat import each other.
    from . import _boxes, _maildir, _seat
    try:
        seat = _seat.resolve(env)
    except _seat.NoIdentity as exc:
        return "", "", (f"no seat: {exc}",)
    split = _seat.split_plus(seat.address)
    base = split[0] if split else seat.address
    root = _maildir.root(env)
    key = (base, str(root))
    if key in _STORES:
        name, how = _STORES[key]
        return name, how, ()
    try:
        box, how = _maildir.resolve_box(base, env)
    except _maildir.NoSuchBox as exc:
        return "", "", (f"seat {base!r} ({seat.source}): no box: {exc}",)
    try:
        resolved_root = root.resolve()
        d = box.resolve()
    except OSError as exc:
        return "", "", (f"seat {base!r}: box {box} could not be read: {exc}",)
    walked: list[str] = []
    while d != resolved_root and d.is_relative_to(resolved_root):
        if (d / _boxes.STORE_MARKER).exists():
            found = f"seat {base!r} ({seat.source}), box {box} ({how}), marker {d / _boxes.STORE_MARKER}"
            _STORES[key] = (d.name, found)
            return d.name, found, ()
        walked.append(str(d))
        d = d.parent
    where = ", ".join(walked) if walked else f"{box}, which is not under {resolved_root}"
    missing = (f"seat {base!r} ({seat.source}), box {box} ({how}): "
               f"no {_boxes.STORE_MARKER} at {where}")
    return "", "", (missing,)


def _refuse(why: str, tried: tuple[str, ...], profile: str = "",
            kind: str = STORE) -> Resolved:
    detail = f"; tried {'; '.join(tried)}" if tried else ""
    return Resolved(mode=kind, profile=profile, tried=tried,
                    refusal=f"no notmuch profile for this seat: {why}{detail}; "
                            f"{VAR}={kind} refuses the host index")


def host_profile(env: dict[str, str] | None = None) -> tuple[str, str]:
    """(host mode's profile name, where it came from): the variable, else
    `notmuch.profile` in mail.json, else SESSIONKIT_PROFILE. A settings file
    that cannot be read leaves the default, and says so."""
    env = os.environ if env is None else env
    from . import _settings          # here, not at import: _settings is the higher layer
    got = _settings.setting(".".join(_settings.NOTMUCH_PROFILE_KEY), env)
    if got.source == _settings.VARIABLE:
        return str(got.value), f"from ${PROFILE_KEY_VAR}"
    if got.source in (_settings.TEMPLATE_LAYER, _settings.HOST_LAYER):
        return got.value, f"from notmuch.profile in {_settings.SHOWN}"   # judged by the caller
    if got.source == _settings.UNREADABLE:
        return SESSIONKIT_PROFILE, f"the default; {_settings.SHOWN} could not be read: {got.why}"
    return SESSIONKIT_PROFILE, "the default"


def profile_name_problem(name: object) -> str:
    """"" when NAME can be a profile: a non-empty string that names one
    directory under notmuch's, never a path out of it."""
    if not isinstance(name, str) or not name.strip():
        return "it is not a name"
    if "/" in name or name in (".", ".."):
        return "a profile is one directory name, never a path"
    return ""


def _host(env: dict[str, str]) -> Resolved:
    name, via = host_profile(env)
    why = profile_name_problem(name)
    if why:
        return Resolved(mode=HOST, via=via, refusal=(
            f"no notmuch profile for this host: {json.dumps(name)} ({via}) is not a "
            f"profile: {why}. The default notmuch config is never read"))
    path, tried = host_profile_file(name, env)
    if path is None:
        return Resolved(mode=HOST, profile=name, via=via, tried=tried, refusal=(
            f'no notmuch profile for this host: profile "{name}" ({via}) has no file; '
            f"tried {'; '.join(tried)}; `message setup` writes it. "
            "The default notmuch config is never read"))
    return Resolved(mode=HOST, config=path, profile=name, via=via, tried=tried)


def _atom_root(env: dict[str, str]) -> tuple[int | None, str, str]:
    """(exit, stdout, why) of ROOT_ASK under ENV, `atom` found on ENV's PATH.
    The exit is None when it never answered: not found, not run, or timed
    out, and why says which. Otherwise why is stderr's last line."""
    exe = shutil.which(ROOT_ASK[0], path=env.get("PATH", os.defpath))
    if exe is None:
        return None, "", "`atom` is not on PATH"
    try:
        done = subprocess.run([exe, *ROOT_ASK[1:]], env=env, capture_output=True,
                              text=True, errors="replace", timeout=ROOT_TIMEOUT, check=False)
    except subprocess.TimeoutExpired:
        return None, "", f"no answer in {ROOT_TIMEOUT} s"
    except OSError as exc:
        return None, "", str(exc)
    last = done.stderr.strip().splitlines()[-1:]
    return done.returncode, done.stdout, last[0] if last else ""


def _root(env: dict[str, str]) -> Resolved:
    code, out, why = _atom_root(env)
    if code == 0:
        named = out.strip()
        if not named:
            return _refuse(f"`{' '.join(ROOT_ASK)}` named no file (empty output)", (),
                           kind=ROOT)
        if not Path(named).is_file():
            return _refuse(f"`{' '.join(ROOT_ASK)}` named {named}, which is not a file", (),
                           kind=ROOT)
        return Resolved(mode=ROOT, config=Path(named), via=" ".join(ROOT_ASK))
    if code == NO_ROOT_EXIT:
        return _host(env)
    exit_text = "did not run" if code is None else f"exit {code}"
    said = f": {why}" if why else ""
    return _refuse(f"`{' '.join(ROOT_ASK)}` {exit_text}{said}", (), kind=ROOT)


def memory_env(env: dict[str, str] | None = None) -> dict[str, str]:
    """ENV (else this process's) for a `memory` verb: a copy with `VAR` set
    to ROOT when `VAR` is unset or empty and a root may be in play (`atom
    root` does anything but exit 3, its "no root" (exits 1 and 2 refuse, as a
    timeout does), or `atom` is missing while `$ATOMSTORE_ROOT` is set).
    Otherwise ENV itself, unchanged."""
    env = os.environ if env is None else env
    if env.get(VAR):
        return env
    if shutil.which(ROOT_ASK[0], path=env.get("PATH", os.defpath)) is None:
        wanted = bool(env.get(ROOT_VAR))
    else:
        wanted = _atom_root(env)[0] != NO_ROOT_EXIT
    return {**env, VAR: ROOT} if wanted else env


def resolve(env: dict[str, str] | None = None) -> Resolved:
    """What this process's notmuch calls read. Never raises: a refusal is a
    value, and `require` turns it into `CouldNotLook`."""
    env = os.environ if env is None else env
    value = mode(env)
    if value == HOST:
        return _host(env)
    if value == ROOT:
        return _root(env)
    if value != STORE:
        return Resolved(mode=value, refusal=(
            f"{VAR}={value!r} is not a mode: it is {HOST!r} (the default), "
            f"{STORE!r} or {ROOT!r}; refusing rather than guess which index to read"))
    if PROFILE_VAR in env:
        profile = env[PROFILE_VAR]
        if profile == "":
            return _refuse(f"{PROFILE_VAR} is set but EMPTY, which notmuch reads as a "
                           f"profile with no name and fails every call (never "
                           f"~/.notmuch-config.)", ())
        path, tried = profile_file(profile, env)
        if path is None:
            return _refuse(f"profile {profile!r} (from {PROFILE_VAR}) has no file", tried,
                           profile)
        return Resolved(mode=STORE, config=path, profile=profile, via=f"{PROFILE_VAR}={profile}",
                        tried=tried)
    store, how, tried = seat_store(env)
    if not store:
        return _refuse(f"{PROFILE_VAR} is unset and the seat has no store", tried)
    path, files = profile_file(store, env)
    if path is None:
        return _refuse(f"profile {store!r} (the seat's store: {how}) has no file", files,
                       store)
    return Resolved(mode=STORE, config=path, profile=store, via=how, tried=files)


def require(env: dict[str, str] | None = None) -> Resolved:
    """`resolve`, raising `_notmuch.CouldNotLook` with the refusal's text.
    Every caller already reports that as "could not look", never as
    "nothing found"."""
    r = resolve(env)
    if r.refused:
        raise _notmuch.CouldNotLook(r.refusal)
    return r


def argv(exe: str, env: dict[str, str] | None = None) -> list[str]:
    """The argv PREFIX for a notmuch call: `[exe, --config=<file>]`, in
    either mode. Raises CouldNotLook on a refusal."""
    return [exe, f"--config={require(env).config}"]


def scrub(env: dict[str, str]) -> dict[str, str]:
    """A copy of ENV without the three variables that override a config."""
    return {k: v for k, v in env.items() if k not in SCRUBBED}


def child_env(env: dict[str, str] | None = None) -> dict[str, str]:
    """The environment for a notmuch child: ENV without `SCRUBBED`, in
    either mode. Raises CouldNotLook on a refusal."""
    env = os.environ if env is None else env
    require(env)
    return scrub(env)


def oracle_env(env: dict[str, str] | None = None) -> dict[str, str]:
    """The environment for a script that runs bare `notmuch` (the mhs
    oracles): `NOTMUCH_CONFIG=<file>` with the other two dropped, in either
    mode. Raises CouldNotLook on a refusal."""
    env = os.environ if env is None else env
    r = require(env)
    return {**scrub(env), "NOTMUCH_CONFIG": str(r.config)}


__all__ = [
    "HOST",
    "MODES",
    "PROFILE_KEY_VAR",
    "PROFILE_VAR",
    "REFUSES_HOST",
    "ROOT",
    "SCRUBBED",
    "SESSIONKIT_PROFILE",
    "STORE",
    "VAR",
    "Resolved",
    "argv",
    "candidates",
    "child_env",
    "clear_cache",
    "host_profile",
    "host_profile_file",
    "kit_profile_config",
    "kit_profiles",
    "memory_env",
    "mode",
    "oracle_env",
    "profile_config",
    "profile_file",
    "profile_name_problem",
    "require",
    "resolve",
    "scrub",
    "seat_store",
]
