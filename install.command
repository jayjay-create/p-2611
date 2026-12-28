#!/bin/zsh -l
# Double click in the Finder: sets Haushalt up and starts it. See README.md.
cd "${0:A:h}" || exit 1
python3.14 -m haushalt.install "$@"
