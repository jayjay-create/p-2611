#!/bin/zsh -l
# Double click in the Finder: ends Haushalt. The data stays. See README.md.
cd "${0:A:h}" || exit 1
python3.14 -m haushalt.install --remove "$@"
