# "host :: dir »", coloured per admin container so it is obvious which one a shell is on.
# Like the old evan-based prompt, the colour isn't reset, so typed commands take it too.
case "$HOST" in
	admin-eu) _monumenta_prompt_color=green ;;
	admin-na) _monumenta_prompt_color=208 ;;  # orange
	admin-as) _monumenta_prompt_color=183 ;;  # light purple
	*)        _monumenta_prompt_color=yellow ;;
esac
PROMPT="%F{$_monumenta_prompt_color}%m :: %2~ %B»%b "
