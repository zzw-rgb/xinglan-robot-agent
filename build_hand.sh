#!/usr/bin/env bash
# Builds rua_hand on robot-pc from what is already installed there.
set -e
cd -- "$(dirname -- "$0")"
S=${LIBFRANKA_SOURCE:-$HOME/libfranka}
W=$HOME/miniconda3/envs/franka/lib/python3.12/site-packages/pylibfranka
g++ -std=c++17 -O2 -Wall hand_width.cpp -I"$S/include" -L"$W" -lfranka -Wl,-rpath,"$W" -Wl,--allow-shlib-undefined -pthread -o rua_hand
