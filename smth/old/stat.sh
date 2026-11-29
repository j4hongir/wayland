#!/bin/bash

date_time=$(date '+%Y-%m-%d %H:%M:%S')

cpu_load=$(grep 'cpu ' /proc/stat | awk '{usage=($2+$4)*100/($2+$4+$5); printf "%.1f", usage}')
cpu_info="CPU Usage: $cpu_load%"

mem_info=$(free -h | awk '/^Mem:/ {printf "Memory: %s / %s", $3, $2}')

disk_info=$(df -h --output=avail,size / | tail -n 1 | awk '{printf "Disk: %s / %s", $1, $2}')

volume=$(pactl get-sink-volume @DEFAULT_SINK@ | awk '{print $5}')
volume_info="Volume: $volume"

brightness=$(brightnessctl get)
max_brightness=$(brightnessctl max)
brightness_percent=$((brightness * 100 / max_brightness))
brightness_info="Brightness: $brightness_percent%"

battery_info="Battery: Not Available"
battery_status=$(upower -i $(upower -e | grep BAT) 2>/dev/null)
if [ -n "$battery_status" ]; then
    battery_percentage=$(echo "$battery_status" | grep -E "percentage" | awk '{print $2}')
    battery_info="Battery: $battery_percentage"
fi

output="Time: $date_time\n$cpu_info\n$mem_info\n$disk_info\n$battery_info\n$brightness_info\n$volume_info"

chosen=$(echo -e "$output" | dmenu -i -b -p "󰣇 " -fn "MartianMono NFM Cond Med:14" -nb "#282828" -nf "#ebdbb2" -sb "#fabd2f" -sf "#282828")

if [ -z "$chosen" ]; then
    exit 0
else
    case $chosen in
        *"CPU Usage"*) kitty -e btop ;;
        *"Memory"*) kitty -e btop ;;
        *"Disk"*) kitty -e btop ;;
        
        *"Time"*) kitty -e ~/./clock ;;
        
        *"Volume"*) pavucontrol ;;
        
        *"Brightness"*) ~/./brightness.sh ;;

        *"Battery"*)  ;;
        
        *)
            echo "Selected option: $chosen"
            ;;
    esac
fi

