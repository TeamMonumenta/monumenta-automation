#!/bin/bash
# Sets up the epic account on an admin container from this directory: oh-my-zsh, the shell, vim and its
# plugins, git, Python packages and Rust. Safe to run again; run it after pulling changes to this directory.
# Files it replaces are moved aside as <name>.pre-dotfiles.<time>, never deleted.
set -euo pipefail

DOTFILES=$(cd "$(dirname "$0")" && pwd)
STAMP=$(date +%Y%m%d-%H%M%S)
OMZ_COMMIT=3655f0065ddc
VIM_PACK=~/.local/share/vim/pack/monumenta/start

step() { printf '\n\e[32m== %s\e[0m\n' "$*"; }

# move_aside <path> [directory to move it into, default beside it]
move_aside() {
	local dest="${2:-$(dirname "$1")}/$(basename "$1").pre-dotfiles.$STAMP"
	mkdir -p "$(dirname "$dest")"
	mv "$1" "$dest"
	echo "moved $1 to $dest"
}

# link <file in DOTFILES> <path in home>
link() {
	local target="$DOTFILES/$1" name=$2
	if [[ -L "$name" && "$(readlink "$name")" == "$target" ]]; then
		return
	fi
	if [[ -e "$name" || -L "$name" ]]; then
		move_aside "$name"
	fi
	ln -s "$target" "$name"
	echo "linked $name -> $target"
}

# checkout <url> <dir> <commit> [directory for moved-aside copies]: clone if missing, then check out the
# commit (fetching if it isn't there). A checkout with changes to tracked files is moved aside and cloned again.
checkout() {
	local url=$1 dir=$2 commit=$3 aside=${4:-}
	if [[ -d "$dir/.git" && -n "$(git -C "$dir" status --porcelain --untracked-files=no)" ]]; then
		move_aside "$dir" $aside
	fi
	if [[ ! -d "$dir/.git" ]]; then
		[[ -e "$dir" ]] && move_aside "$dir" $aside
		git clone -q "$url" "$dir"
	fi
	if ! git -C "$dir" cat-file -e "$commit^{commit}" 2>/dev/null; then
		git -C "$dir" fetch -q origin
	fi
	git -C "$dir" -c advice.detachedHead=false checkout -q "$commit"
	echo "$(basename "$dir") at $commit"
}

step "oh-my-zsh"
checkout https://github.com/ohmyzsh/ohmyzsh.git ~/.oh-my-zsh "$OMZ_COMMIT"

step "Shell, vim and git config"
link zshenv ~/.zshenv
link zshrc ~/.zshrc
link vimrc ~/.vimrc
link gitconfig ~/.gitconfig
if [[ "$(getent passwd "$(id -un)" | cut -d: -f7)" != */zsh ]]; then
	echo "Login shell isn't zsh: as root, chsh -s /usr/bin/zsh $(id -un)"
fi

step "Vim plugins"
mkdir -p "$VIM_PACK"
grep -vE '^[[:space:]]*(#|$)' "$DOTFILES/vim-plugins.txt" | while read -r repo commit; do
	# Moved-aside copies go outside pack/, where vim would still load them
	checkout "https://github.com/$repo.git" "$VIM_PACK/${repo#*/}" "$commit" ~/.local/share/vim/pre-dotfiles
done
vim -Es -u NONE -c 'set packpath^=~/.local/share/vim' -c 'packloadall' -c 'silent! helptags ALL' -c 'qa!' || true

step "Python packages"
# Ubuntu 24.04's pip refuses --user installs without --break-system-packages; 22.04's doesn't know the flag.
pip_install() {
	local py=$1
	shift
	local flags=(--user --quiet)
	if "$py" -m pip help install | grep -q -- --break-system-packages; then
		flags+=(--break-system-packages)
	fi
	"$py" -m pip install "${flags[@]}" "$@"
}
pip_install python3 -r "$DOTFILES/../docker/automation-bot-requirements.txt"
echo "python3: docker/automation-bot-requirements.txt installed"
if command -v pypy3 >/dev/null; then
	if pypy3 -m pip --version >/dev/null 2>&1; then
		pip_install pypy3 -r "$DOTFILES/pypy3-requirements.txt"
		echo "pypy3: dotfiles/pypy3-requirements.txt installed"
	else
		echo "pypy3 has no pip: install it with get-pip.py, then run this again" >&2
	fi
fi

step "Rust"
if [[ -x ~/.cargo/bin/rustup ]]; then
	echo "rustup already installed"
else
	curl -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal --no-modify-path
fi

step "Done"
echo "Log in again (or run: exec zsh) to pick up the shell changes."
