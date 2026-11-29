#!/bin/bash
options="restart\nquit\nlock\nsuspend\nreboot\nshutdown"
chosen=$(echo -e "$options" | tofi --auto-accept-single false --prompt-text "> ")

if [ -z "$chosen" ]; then
    exit 0
else
    case $chosen in
        restart*)  swaymsg reload ;;
        quit*)     swaymsg exit ;;
        lock*)     swaylock -f -i ~/wayland/walls/gradient.jpg ;;
        suspend)   systemctl suspend ;;
        reboot)    systemctl reboot ;;
        shutdown)  systemctl poweroff ;;
    esac
fi
