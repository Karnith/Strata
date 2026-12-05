# Strata access from this PC's home LAN

Observed October 8, 2026: Windows Ethernet is Private, `192.168.1.63/24`.
Podman uses WSL mirrored networking. Strata publishes `0.0.0.0:8089` to container
port 8080, listens on `0.0.0.0` inside the container, and has an API key configured.
The Windows host received HTTP 200 at localhost and its LAN address, while a second
device on the home LAN could not connect. No dedicated 8089 allow rule was found in
Windows or Hyper-V; the WSL Hyper-V firewall has a blocking inbound default.

The firewall is the leading explanation; a successful remote test is required to
confirm the fix. Host-local requests do not test the remote inbound firewall path.
The NordLynx adapter was disconnected during the later checks.

After explicit approval, both rules were applied on October 8, 2026 and their
enabled state, TCP port and remote-subnet scope were verified. The Windows rule is
Private-only; the Hyper-V rule applies to the WSL creator ID. The host still returns
HTTP 200 at its LAN address. The user confirmed that the page now loads from the
other home-LAN device. An unauthenticated request to `/v1/models` returned HTTP 401,
confirming that API authentication remains required.

## Apply the rules

In **Administrator PowerShell**:

```powershell
& D:\Strata\tools\enable_strata_lan.ps1
```

The script adds or updates only its two named rules: Windows inbound TCP 8089 on
the Private profile, and Hyper-V inbound TCP 8089 for WSL. Both restrict remote
addresses to `192.168.1.0/24`. It preserves the default firewall policies and
existing port proxies. No Strata, Podman, or WSL restart is needed.
Results are written to `D:\Strata\.strata-lan-result.json` without credentials.
To preview without elevation, add `-WhatIf`.

From another device on this subnet, open `http://192.168.1.63:8089/`. On another
Windows PC, check TCP reachability with:

```powershell
Test-NetConnection 192.168.1.63 -Port 8089
```

The web app may ask for the configured Strata API key. If the TCP test still fails
after the rules are applied, check whether the device uses a guest Wi-Fi network
or the access point isolates clients. A VPN on the client can also change its route.
The observed IP can change with DHCP; check the current Ethernet address if needed.

## Remove these rules

In Administrator PowerShell:

```powershell
& D:\Strata\tools\enable_strata_lan.ps1 -Remove
```

References: [Microsoft's WSL LAN networking instructions](https://learn.microsoft.com/en-us/windows/wsl/networking#mirrored-mode-networking)
and [Hyper-V firewall rules](https://learn.microsoft.com/en-us/powershell/module/netsecurity/new-netfirewallhypervrule).
