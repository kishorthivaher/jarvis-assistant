# JARVIS private-network deployment plan

## User requirement

Only the owner's explicitly approved devices may connect. The JARVIS API and device-control endpoints must not be directly reachable from the public internet. Android and Windows devices must be able to reach the owner's JARVIS host while using different networks.

## Intended topology

- Run the JARVIS backend on an owner-controlled always-on host (for example, the Windows PC or a small home server), not on the public Render web endpoint.
- Use a self-hosted WireGuard VPN as the only remote entry point.
- Expose only the WireGuard UDP listener on the owner's own internet connection. Do not expose Flask, the JARVIS web dashboard, or device-control routes to the public interface.
- Give the VPN server and each enrolled device a distinct private tunnel address (for example, a dedicated 10.77.0.0/24 subnet).
- Bind the JARVIS service to the VPN interface/private address and configure the host firewall to accept JARVIS traffic only from the VPN subnet. Same-LAN access can use a separately controlled LAN rule if the owner wants it.
- Enrol each WireGuard peer manually. Removing a peer disables network reachability; JARVIS device-token revocation remains a separate required control.
- Keep owner-mobile approval, one temporary slot, one permanent slot, session expiry, and per-device token checks active even inside the VPN. A VPN address is never treated as proof of identity.

## Public-IP and ISP constraints

A private LAN address such as 192.168.x.x works only on the same local network. It cannot route a phone on mobile data or another Wi-Fi back into the home network.

For a self-hosted WireGuard endpoint with no third-party relay, the home connection must accept inbound UDP traffic. This normally requires:
- a public IPv4 address (static is easiest; a dynamic public IP can use owner-controlled DDNS), or working public IPv6;
- router/firewall control to forward one WireGuard UDP port to the VPN host; and
- an ISP connection that is not behind CGNAT, unless the ISP supplies a public IP or IPv6 inbound access.

If the ISP uses CGNAT and cannot provide public inbound connectivity, a direct no-relay home-hosted VPN cannot be reached from outside. A publicly reachable VPS or third-party mesh/VPN coordination/relay service would then be needed, which conflicts with a strict no-public-relay requirement.

## Migration gates

1. Confirm the ISP connection has public IPv4 or usable inbound IPv6 and that router port forwarding is available.
2. Deploy WireGuard on the owner-controlled host and enroll only the owner's Android phone and Windows PC.
3. Verify VPN routing from both home Wi-Fi and mobile data.
4. Move the development JARVIS backend to the owner-controlled host and test it through the VPN.
5. Restrict firewall and Flask binding to the VPN/LAN interfaces; verify the public address cannot reach JARVIS HTTP routes.
6. Run device pairing, expiry, revocation, reconnect, and cross-network regression tests.
7. Only after owner approval, plan any production cutover. Do not change the existing Render deployment or main branch during development.

## Current state

This document is a design and migration gate only. WireGuard is not installed or configured, the Flask backend is not yet moved off Render, and the public Render URL remains internet-reachable. Do not describe the current deployment as private-network-only.