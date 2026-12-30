#!/bin/zsh
# 더블클릭하면 Smart-PIC 개인용 맥 서버가 켜집니다.
cd "$(dirname "$0")"
zsh "./scripts/start-personal-server.sh"
echo
echo "서버를 끄려면 이 창에서 Control-C 를 누르세요."
read -k 1 "?창을 닫으려면 아무 키나 누르세요."
