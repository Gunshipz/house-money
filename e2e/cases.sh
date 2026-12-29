#!/bin/sh
# Every browser test, one command per line. Run one at a time, or several on a strong computer. "cases.sh quick" lists fewer.
sed -n 's/^def case_\([a-z0-9_]*\).*/\1/p' e2e/trouble.py | sed 's|^|python e2e/trouble.py |'
[ "$1" = quick ] && skip=war  # over two minutes on its own
# "end" checks what is left over, so something has to be sold first
sed -n 's/^def case_\([a-z0-9_]*\).*/\1/p' e2e/auction.py | sed "/^aftersale$/d; /^${skip:-none}$/d; s/^end$/aftersale end/; s|^|python e2e/auction.py |"
echo "python e2e/sound.py"
[ "$1" = quick ] && exit 0
# the long ones run as parts (their case_ functions), each on its own server
for f in phones admin screens elders hosts attacks; do sed -n 's/^def case_\([a-z0-9_]*\).*/\1/p' e2e/$f.py | sed "s|^|python e2e/$f.py |"; done
sed -n 's/^def case_\([a-z0-9_]*\).*/\1/p' e2e/kids.py | sed "s|^|python e2e/kids.py |; s|mash.*|& --mins 3|"
echo "python e2e/auto.py --short"
echo "python e2e/fuzz.py --seed 1 --minutes 3"
echo "python e2e/nights.py styles"
echo "python e2e/nights.py mixed"
echo "PARTY_KEY=1225 PARTY_DATA=/tmp/d python e2e/practice.py 8000 & sleep 3; PARTY_KEY=1225 python e2e/run.py --base http://127.0.0.1:8000 --quick --wipe"
