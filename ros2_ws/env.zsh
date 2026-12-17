source /opt/ros/jazzy/setup.zsh
source "${0:A:h}/.venv/bin/activate"
if [[ $1 != build && -f "${0:A:h}/install/setup.zsh" ]]; then
  source "${0:A:h}/install/setup.zsh"
fi
