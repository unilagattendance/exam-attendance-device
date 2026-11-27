# Copy this file to wifi_config.py ON THE PICO and fill it in.
# wifi_config.py is never uploaded to GitHub, so passwords and the token stay private.

# Wi-Fi networks the device may use, tried in order (a phone hotspot works).
WIFI_NETWORKS = [
    ("MyPhoneHotspot", "hotspot-password"),
    # ("CampusWiFi", "password"),
]

# The secret token shown ONCE when you registered this device in the web app
# (Admin -> Devices). Paste it between the quotes.
DEVICE_TOKEN = "paste-the-device-token-here"
