#!/usr/bin/env python3
"""Sample a native Linux kart-node over loopback. Only aggregate statistics go to stdout."""
import argparse
import ipaddress
import json
import os
from pathlib import Path
import socket
import subprocess
import time


def read_host(interface):
    pid = subprocess.check_output(
        ['systemctl', 'show', 'kart-node', '-p', 'MainPID', '--value'],
        text=True, timeout=3).strip()
    process = Path('/proc', pid, 'stat').read_text().split(') ', 1)[1].split()
    cpu = [list(map(int, line.split()[1:9])) for line in
           Path('/proc/stat').read_text().splitlines() if line.startswith('cpu')]
    net = next(line.split(':', 1)[1].split() for line in
               Path('/proc/net/dev').read_text().splitlines()
               if line.strip().startswith(interface + ':'))
    udp = dict(zip(*(line.split()[1:] for line in Path('/proc/net/snmp').read_text().splitlines()
                     if line.startswith('Udp:'))))
    return dict(t=time.monotonic(), pid=int(pid), started=int(process[19]),
                proc=(int(process[11]) + int(process[12])) / os.sysconf('SC_CLK_TCK'),
                cpu=cpu, tx=int(net[8]), dropped=sum(int(net[i]) for i in (2, 3, 10, 11)),
                udp=int(udp['InErrors']) + int(udp['SndbufErrors']),
                rss=int(process[21]) * os.sysconf('SC_PAGE_SIZE') / 1048576)


def read_game(ip):
    # Verify the real IP certificate without opening any external connection.
    raw = subprocess.check_output(
        ['curl', '-q', '--noproxy', '*', '--max-time', '3', '-fsS',
         '--resolve', f'{ip}:443:127.0.0.1', f'https://{ip}/multiplayer/healthz'],
        timeout=4)
    return json.loads(raw)


def sample(old, new, health):
    dt = new['t'] - old['t']
    n = len(new['cpu']) - 1
    if (new['pid'], new['started'], n) != (old['pid'], old['started'], len(old['cpu']) - 1):
        raise RuntimeError('node process or CPUs changed during measurement')
    busy = []
    for a, b in zip(old['cpu'], new['cpu']):
        ticks = sum(b) - sum(a)
        busy.append(100 * (1 - (b[3] - a[3]) / ticks))
    return dict(time=int(time.time()), host=socket.gethostname(), cpus=n,
                node=health['nodeId'], pid=new['pid'], players=health['players'],
                rooms=health['rooms'], rss=round(new['rss'], 1),
                cpu=round(100 * (new['proc'] - old['proc']) / (dt * n), 3),
                busy=round(busy[0], 3), hottest=round(max(busy[1:]), 3),
                txMbps=round(8 * (new['tx'] - old['tx']) / dt / 1e6, 3),
                drops=new['dropped'] - old['dropped'], udpErrors=new['udp'] - old['udp'],
                pending=health['outboxPending'], writeFail=health['outboxWriteFailing'],
                webrtc=health['webrtc'])


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('ip', type=ipaddress.IPv4Address, help='public IPv4 on the TLS certificate')
    parser.add_argument('--interface', default='ens5')
    parser.add_argument('--count', type=int, default=120, help='5 second intervals (60–720)')
    args = parser.parse_args()
    if not 60 <= args.count <= 720:
        parser.error('choose 60–720 samples')
    old = read_host(args.interface)
    for _ in range(args.count):
        time.sleep(max(0, old['t'] + 5 - time.monotonic()))
        new = read_host(args.interface)
        print(json.dumps(sample(old, new, read_game(args.ip)), separators=(',', ':')), flush=True)
        old = new


if __name__ == '__main__':
    run()
