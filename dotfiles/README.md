# Admin container dotfiles

The `epic` account's shell, vim and git setup on the admin containers (admin-na, admin-eu, admin-as). The files in
`~` are links into this directory, so a change made on any admin container shows up in `git status` of `~/automation`
and goes in by commit like any other change; the other containers get it when they pull.

Set up or update an admin container, as `epic`, with `~/automation` checked out:

```
~/automation/dotfiles/install.sh
```

It is safe to run again, and should be after pulling changes here. It checks out oh-my-zsh and the vim plugins at the
commits pinned in `install.sh` and `vim-plugins.txt`, links `~/.zshenv`, `~/.zshrc`, `~/.vimrc` and `~/.gitconfig`
here, installs the Python packages for `python3` (the bot image's, `docker/automation-bot-requirements.txt`) and
`pypy3` (`pypy3-requirements.txt`), and installs Rust with rustup. Anything it replaces is moved aside as
`<name>.pre-dotfiles.<time>`.

- `zshrc`, `zshenv`: the shell. oh-my-zsh never updates itself; to update it, change `OMZ_COMMIT` in `install.sh`.
- `zsh-custom/`: oh-my-zsh's custom directory. `themes/monumenta.zsh-theme` colours the prompt per container;
  every `*.zsh` file is loaded, so shared functions go there (`k8s.zsh`, `copy.zsh`).
- `vimrc`, `vim-plugins.txt`: vim, with plugins as vim's own packages in `~/.local/share/vim/pack/monumenta/start`.
- `gitconfig`, `gitignore_global`: git. Commits are TeamMonumenta's unless the ssh client sends who is connecting,
  which the shell turns into `GIT_AUTHOR_*`/`GIT_COMMITTER_*` (the `LC_SSH_USER` block in `zshrc`). To be known, add
  yourself there, and to the client's `~/.ssh/config` entry for the admin containers: `SetEnv LC_SSH_USER=<name>`.
- `~/.localrc`, if it exists, is sourced last, for anything personal.
