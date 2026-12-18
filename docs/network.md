# Network

- **NetworkManager owns ethernet + wifi** (`flarium-network daemon`,
  started by `flarium-session` after udev/dbus). `plasma-nm` in the panel
  talks to it; saved connections live in
  `/etc/NetworkManager/system-connections/` (0600, passwords never in
  setup files).
- **Wifi backend: wpa_supplicant** (widest hardware support, what plasma-nm
  is tested against). iwd is the documented alternative — set
  `wifi.backend=iwd` in `/etc/NetworkManager/conf.d/` and run iwd instead;
  never both. Packages (converted `.airp` in the signed OpenFiddles index):
  `networkmanager networkmanager-cli networkmanager-wifi wpa_supplicant
  wireless-regdb dhcpcd iproute2` (`scripts/kde-rootfs.sh` PACKAGES_NETWORK;
  small-base list already carries networkmanager + wpa_supplicant).
- **Fallback:** if NetworkManager is absent, `flarium-network up` does the
  old bounded udhcpc wired-DHCP lease. The two never run together.
- **Status:** `flarium-network status` (interfaces, NM device state,
  addresses, routes, DNS), `flarium-network wifi` lists visible networks.
- **Installer/setup:** the cage installer Network step records SSID only;
  the password goes straight to a 0600 NetworkManager/wpa_supplicant
  connection at install time, never into choices/setup.conf.
- Honest gap: no wifi hardware in the sandbox — daemon start + nmcli
  status are testable in chroot, real association needs Alyshia's machine.
