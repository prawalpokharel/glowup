# glowup shell setup.
#
# This file lives in ~/.glowup and is loaded by one line in your ~/.zshrc.
# `glowup undo` removes both. Nothing here changes any file on your computer:
# it only sets things up for the terminal window you are in.
#
# Everything is written to stay out of the way of a setup you already have:
# an alias, prompt or plugin that already exists is left alone.

# The whole file is one command group. zsh reads a group to its closing brace
# before running any of it, so a copy of this file that was cut short does
# nothing at all (the line in ~/.zshrc checks that it parses first).
{
[[ -o interactive ]] || return 0
(( ${+GLOWUP_LOADED} )) && return 0
typeset -g GLOWUP_LOADED=1
typeset -g GLOWUP_DIR=${${(%):-%x}:A:h}

# If your own setup turns on strict options (`setopt nounset` or `errexit`),
# they are switched off while this file loads and put back at the end, so
# glowup and the two plugins never trip over them. Every function below
# starts with `emulate -L zsh` for the same reason.
typeset -g _glowup_strict=''
[[ -o nounset ]] && _glowup_strict+=' nounset'
[[ -o errexit ]] && _glowup_strict+=' errexit'
unsetopt nounset errexit

# ---- icons -------------------------------------------------------------------
# Icons need the bundled Nerd Font, which glowup only sets in these terminals.
# Anywhere else we fall back to plain text so you never see empty boxes.
typeset -g _glowup_icons=0
case ${TERM_PROGRAM:-} in
  Apple_Terminal|iTerm.app|ghostty) _glowup_icons=1 ;;
esac
[[ -n ${GLOWUP_ICONS:-} ]] && _glowup_icons=$GLOWUP_ICONS
# Icons are Unicode characters, and zsh can only print them in a UTF-8
# locale. Try one in a throwaway subshell: if that fails, use plain text.
if (( _glowup_icons )); then
  ( : $'\u276f' ) 2>/dev/null || _glowup_icons=0
fi

# ---- is there a setup of yours to stay out of the way of? ---------------------
# A prompt framework (powerlevel10k, oh-my-zsh, starship, pure), or a prompt
# you set yourself, always wins: glowup then leaves the prompt alone and
# stays quiet at startup (powerlevel10k's instant prompt objects to output).
typeset -g _glowup_own_prompt=0
if (( ${+functions[p10k]} || ${+functions[starship_precmd]} || ${+functions[prompt_pure_setup]} \
      || ${+functions[prompt_powerlevel10k_setup]} || ${+functions[prompt_powerlevel9k_setup]} )) \
   || [[ -n ${ZSH:-}${ZSH_THEME:-}${STARSHIP_SHELL:-}${POWERLEVEL9K_MODE:-}${P9K_VERSION:-} ]]; then
  _glowup_own_prompt=1
else
  # The prompts zsh and the common systems start with. Anything else was
  # set by you (in ~/.zshrc, before glowup's line).
  case ${PROMPT:-} in
    ''|'%m%# '|'%n@%m %1~ %# '|'%n@%m %~ %# '|'[%n@%m %1~]%(#.#.$) '|'[%n@%m]%~%# '|'%n@%m:%~%# ') ;;
    *) _glowup_own_prompt=1 ;;
  esac
  [[ -n ${RPROMPT:-} ]] && _glowup_own_prompt=1
fi

# ---- friendlier defaults -----------------------------------------------------
# Only when glowup created your ~/.zshrc. If you already had one, the shell
# options you chose (or left off) stay exactly as they are.
if [[ -e $GLOWUP_DIR/fresh ]]; then
  setopt interactive_comments   # pasting a line that starts with # is harmless
  setopt auto_cd                # typing a folder name goes into it
  setopt no_beep
fi

# Colours for `ls`.
if [[ $OSTYPE == darwin* ]]; then
  : ${CLICOLOR:=1}
  export CLICOLOR
elif (( ! ${+aliases[ls]} )); then
  alias ls='ls --color=auto'
fi

# Tab completion that ignores upper/lower case and shows a menu.
if (( ! ${+functions[compdef]} )); then
  autoload -Uz compinit
  [[ -d $GLOWUP_DIR/cache ]] || mkdir -p $GLOWUP_DIR/cache 2>/dev/null
  compinit -i -d $GLOWUP_DIR/cache/zcompdump 2>/dev/null
  zstyle ':completion:*' matcher-list 'm:{a-z}={A-Za-z}'
  zstyle ':completion:*' menu select
fi

# ---- beginner aliases --------------------------------------------------------
# Only added when the name is free, so nothing of yours is ever replaced.
_glowup_alias() {
  emulate -L zsh
  (( ${+aliases[$1]} || ${+functions[$1]} || ${+commands[$1]} )) || alias "$1=$2"
}
_glowup_alias ll        'ls -lh'      # list files with sizes and dates
_glowup_alias la        'ls -lAh'     # the same, including hidden files
_glowup_alias ..        'cd ..'       # go up one folder
_glowup_alias ...       'cd ../..'    # go up two folders
_glowup_alias home      'cd ~'
_glowup_alias desktop   'cd ~/Desktop'
_glowup_alias downloads 'cd ~/Downloads'
_glowup_alias cls       'clear'
if [[ $OSTYPE == darwin* ]]; then
  _glowup_alias show    'open .'      # show this folder in Finder
else
  _glowup_alias show    'xdg-open .'
fi
unfunction _glowup_alias

# `glowup undo` should work from here even if glowup was installed somewhere
# that is not on your PATH. The launcher runs the copy that set this up.
if (( ! ${+commands[glowup]} && ! ${+functions[glowup]} && ! ${+aliases[glowup]} )) \
   && [[ -x $GLOWUP_DIR/launcher ]]; then
  glowup() { "$GLOWUP_DIR/launcher" "$@" }
fi

# ---- welcome banner ----------------------------------------------------------
if (( ! ${+functions[starter]} && ! ${+commands[starter]} )); then
  starter() {
    emulate -L zsh
    case ${1:-} in
      # Created fresh and never through a link: remove the name, then make a new file.
      off) rm -f -- $GLOWUP_DIR/quiet; setopt noclobber; : > $GLOWUP_DIR/quiet; print "Welcome message hidden. Bring it back with: starter on"; return ;;
      on)  rm -f -- $GLOWUP_DIR/quiet; print "Welcome message is back on." ;;
    esac
    local sparkle='*'
    (( _glowup_icons )) && sparkle=$'\u2728'
    local open_cmd='open .       ' open_text='show this folder in Finder'
    [[ $OSTYPE == darwin* ]] || { open_cmd='show         '; open_text='show this folder in your file manager' }
    print -P ""
    print -P "  %B%F{magenta}${sparkle} Your terminal got a glowup.%f%b Five commands to try:"
    print -P ""
    print -P "    %B%F{green}ll%f%b             see what is in this folder"
    print -P "    %B%F{green}cd Desktop%f%b     go into a folder"
    print -P "    %B%F{green}..%f%b             go back up one folder"
    print -P "    %B%F{green}${open_cmd}%f%b ${open_text}"
    print -P "    %B%F{green}starter%f%b        show this list again"
    print -P ""
    print -P "  %F{8}Tab finishes a half-typed name. The right arrow accepts a grey suggestion.%f"
    print -P "  %F{8}Hide this: starter off    Put everything back: glowup undo%f"
  }
  if [[ ! -e $GLOWUP_DIR/quiet && ${GLOWUP_BANNER:-1} != 0 ]] \
     && (( ! _glowup_own_prompt || ${GLOWUP_BANNER:-0} == 1 )); then
    starter
  fi
fi

# A plain-English message when a command does not exist.
if (( ! ${+functions[command_not_found_handler]} )); then
  command_not_found_handler() {
    emulate -L zsh
    print -u2 -r -- "Hmm, '$1' is not a command this computer knows."
    print -u2 -r -- "Check the spelling, or type 'starter' for a few commands to try."
    return 127
  }
fi

# ---- prompt ------------------------------------------------------------------
# Left alone if you already have a prompt of your own (see the top of this
# file). GLOWUP_PROMPT=1 forces glowup's prompt, GLOWUP_PROMPT=0 forbids it.
if [[ ${GLOWUP_PROMPT:-} == 1 ]] || { (( ! _glowup_own_prompt )) && [[ ${GLOWUP_PROMPT:-} != 0 ]] }; then
  setopt prompt_subst
  autoload -Uz add-zsh-hook vcs_info
  zmodload zsh/datetime 2>/dev/null

  # On a Mac without the developer tools, /usr/bin/git is a stub that pops
  # up an install dialog. Never call it in that case.
  typeset -g _glowup_git=0
  if (( ${+commands[git]} )); then
    if [[ $OSTYPE == darwin* && ${commands[git]} == /usr/bin/git ]]; then
      xcode-select -p >/dev/null 2>&1 && _glowup_git=1
    else
      _glowup_git=1
    fi
  fi
  zstyle ':vcs_info:*:glowup:*' enable git
  zstyle ':vcs_info:git:glowup:*' check-for-changes true
  zstyle ':vcs_info:git:glowup:*' unstagedstr '*'
  zstyle ':vcs_info:git:glowup:*' stagedstr '+'
  zstyle ':vcs_info:git:glowup:*' formats '%b%u%c'
  zstyle ':vcs_info:git:glowup:*' actionformats '%b (%a)%u%c'

  typeset -g _glowup_started=0 _glowup_branch='' _glowup_took=''
  _glowup_preexec() { emulate -L zsh; _glowup_started=${EPOCHSECONDS:-0} }
  _glowup_precmd() {
    emulate -L zsh
    _glowup_took=''
    if (( _glowup_started > 0 && ${EPOCHSECONDS:-0} - _glowup_started >= 5 )); then
      local secs=$(( EPOCHSECONDS - _glowup_started ))
      if (( secs >= 60 )); then
        _glowup_took="  %F{yellow}took $(( secs / 60 ))m $(( secs % 60 ))s%f"
      else
        _glowup_took="  %F{yellow}took ${secs}s%f"
      fi
    fi
    _glowup_started=0
    _glowup_branch=''
    if (( _glowup_git )); then
      vcs_info glowup 2>/dev/null
      if [[ -n ${vcs_info_msg_0_:-} ]]; then
        # Double any % so a branch name can never be read as a prompt code.
        local name=${vcs_info_msg_0_//\%/%%}
        if (( _glowup_icons )); then
          _glowup_branch="  %F{magenta}"$'\ue0a0'" ${name}%f"
        else
          _glowup_branch="  %F{magenta}on ${name}%f"
        fi
      fi
    fi
  }
  add-zsh-hook preexec _glowup_preexec
  add-zsh-hook precmd _glowup_precmd

  if (( _glowup_icons )); then
    typeset -g _glowup_folder=$'\uf07c  '
    typeset -g _glowup_arrow=$'\u276f'
  else
    typeset -g _glowup_folder=''
    typeset -g _glowup_arrow='>'
  fi
  # Line 1: folder, git branch, how long the last command took.
  # Line 2: an arrow that is green after success and red after an error.
  PROMPT=$'\n''%B%F{blue}${_glowup_folder}%~%f%b${_glowup_branch}${_glowup_took}'$'\n''%(?.%F{green}.%F{red})${_glowup_arrow}%f '
  RPROMPT=''
fi

# ---- suggestions as you type -------------------------------------------------
# The two plugins below run on every key press, under whatever options your
# shell has at that moment. With `ksh_arrays` on they print errors on each
# key, so in that case they are not loaded at all.
typeset -g _glowup_plugins=1
[[ -o ksharrays ]] && _glowup_plugins=0
if (( _glowup_plugins && ! ${+functions[_zsh_autosuggest_start]} )) \
   && [[ -r $GLOWUP_DIR/plugins/zsh-autosuggestions/zsh-autosuggestions.zsh ]]; then
  : ${ZSH_AUTOSUGGEST_HIGHLIGHT_STYLE:='fg=8'}
  source $GLOWUP_DIR/plugins/zsh-autosuggestions/zsh-autosuggestions.zsh
fi

# ---- colours as you type (must be loaded last) -------------------------------
if (( _glowup_plugins && ! ${+functions[_zsh_highlight]} )) \
   && [[ -r $GLOWUP_DIR/plugins/zsh-syntax-highlighting/zsh-syntax-highlighting.zsh ]]; then
  typeset -ga ZSH_HIGHLIGHT_HIGHLIGHTERS
  (( ${#ZSH_HIGHLIGHT_HIGHLIGHTERS} )) || ZSH_HIGHLIGHT_HIGHLIGHTERS=(main brackets)
  source $GLOWUP_DIR/plugins/zsh-syntax-highlighting/zsh-syntax-highlighting.zsh
fi

# Put back any strict options that were on when this file started.
if [[ -n $_glowup_strict ]]; then
  setopt ${=_glowup_strict}
fi
unset _glowup_strict
true
}
