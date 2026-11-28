#!/bin/zsh
root="${0:A:h}"
/usr/bin/python3 -u "$root/scan.py" "$@"
result=$?
if [[ -t 0 && -t 1 ]]; then
    print '\n按回车键结束。'
    read -r
fi
exit "$result"
