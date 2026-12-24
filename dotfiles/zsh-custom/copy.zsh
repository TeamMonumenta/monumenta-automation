# Copying build files out to the shards. Loaded by oh-my-zsh from ZSH_CUSTOM.

fastcopy() {
	if [[ $# -ne 2 ]]; then
		echo "Usage: fastcopy <source> <dest>" >&2
		return 1
	fi
	rclone copy "$1" "$2" --links --transfers 32
}

# _copy_to_shards <dir glob> <files...>: copy each file or directory, given by any path inside
# ~/project_epic, to the same relative path in every shard directory the glob matches.
_copy_to_shards() {
	local shards=(${~1}(N/)) shard f rel_path
	shift
	if (( ${#shards} == 0 )); then
		echo "No shard directories found" >&2
		return 1
	fi
	for shard in $shards; do
		for f in "$@"; do
			if [[ ! -e "$f" ]]; then echo "Skipping '$f' - file not found"; continue; fi
			rel_path=$(realpath --no-symlinks --relative-to="$HOME/project_epic" "$f")
			if [[ "$rel_path" == '.' ]]; then echo "Skipping '$f' - use the bot instead"; continue; fi
			if [[ "$rel_path" == ..* ]]; then echo "Skipping '$f' - file not in expected path"; continue; fi
			echo "Copying '$f' to '$shard/$rel_path'"
			if [[ -d "$f" ]]; then
				rsync -a --delete --force "${f%/}/" "$shard/$rel_path"
			else
				command cp -af "$f" "$shard/$rel_path"
			fi
		done
	done
}

# Copies files from project_epic to play. Some files can't be hotfixed across server versions,
# so it asks first if any play shard runs a different paperclip jar than build.
hotfix() {
	local build_jar=$(basename "$(realpath ~/project_epic/server_config/paperclip.jar)") shard jar differ=0
	for shard in ~/play/m[0-9]*(N/); do
		jar=$(basename "$(realpath "$shard/server_config/paperclip.jar" 2>/dev/null)")
		[[ "$jar" != "$build_jar" ]] && differ=1
	done
	if (( differ )); then
		echo -en "\e[31mDifferent server versions detected! Be careful, some files \e[1;31mCANNOT\e[0;31m be hotfixed to play across versions. Check to make sure first. Enter to confirm, Ctrl+C to cancel\e[0m"
		read -r || { echo "\nCancelled"; return 1; }
		echo "Confirmed"
	fi
	_copy_to_shards "$HOME/play/m[0-9]*" "$@"
}

# Copies files from project_epic to stage
copytostage() {
	_copy_to_shards "$HOME/stage/m[0-9]*" "$@"
}

# Copies files from project_epic to volt
copytovolt() {
	_copy_to_shards "$HOME/volt/m[0-9]*" "$@"
}
