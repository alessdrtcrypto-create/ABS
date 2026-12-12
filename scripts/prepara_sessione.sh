#!/bin/bash
# Prepara una sessione programmata: scarica (o aggiorna) il repository ABS sul ramo di lavoro e installa i pacchetti.
B=claude/amazing-mccarthy-5s1i8c
if [ -d .git ] && git remote -v | grep -qi 'alessdrtcrypto-create/ABS'; then D=.;
elif [ -d ABS/.git ]; then D=ABS;
else git clone -q https://github.com/alessdrtcrypto-create/ABS ABS && D=ABS; fi
cd "$D" && git fetch -q origin $B && git checkout -q $B && git pull -q origin $B
pip install -q -r requirements.txt >/dev/null 2>&1
pwd
