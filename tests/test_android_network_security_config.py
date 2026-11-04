"""Guard Android cleartext networking to explicitly approved local dev hosts."""
import pathlib
import re
import unittest
import xml.etree.ElementTree as ET


ROOT = pathlib.Path(__file__).resolve().parents[1]
ANDROID_NS = "{http://schemas.android.com/apk/res/android}"


class AndroidNetworkSecurityConfigTests(unittest.TestCase):
    def test_manifest_references_network_security_config_and_disables_global_cleartext(self):
        manifest = ET.parse(
            ROOT / "android" / "app" / "src" / "main" / "AndroidManifest.xml"
        ).getroot()
        application = manifest.find("application")
        self.assertIsNotNone(application)
        self.assertEqual(
            application.get(ANDROID_NS + "usesCleartextTraffic"), "false"
        )
        self.assertEqual(
            application.get(ANDROID_NS + "networkSecurityConfig"),
            "@xml/network_security_config",
        )

    def test_only_local_development_hosts_can_use_cleartext(self):
        config = ET.parse(
            ROOT / "android" / "app" / "src" / "main" / "res" / "xml"
            / "network_security_config.xml"
        ).getroot()
        base = config.find("base-config")
        self.assertIsNotNone(base)
        self.assertEqual(base.get("cleartextTrafficPermitted"), "false")

        domain_configs = config.findall("domain-config")
        self.assertEqual(len(domain_configs), 1)
        local_config = domain_configs[0]
        self.assertEqual(local_config.get("cleartextTrafficPermitted"), "true")
        hosts = {
            (node.text or "").strip()
            for node in local_config.findall("domain")
        }
        self.assertEqual(hosts, {"localhost", "127.0.0.1", "10.0.2.2"})
        self.assertTrue(
            all(node.get("includeSubdomains") == "false"
                for node in local_config.findall("domain"))
        )

    def test_gradle_base_url_validation_matches_the_local_cleartext_allowlist(self):
        gradle = (
            ROOT / "android" / "app" / "build.gradle.kts"
        ).read_text(encoding="utf-8")
        match = re.search(r'Regex\("([^"]+)"\)', gradle)
        self.assertIsNotNone(match)
        # Gradle Kotlin string literals escape regex backslashes once.
        pattern = match.group(1).replace("\\\\", "\\")
        allowed = re.compile(pattern)
        self.assertTrue(allowed.fullmatch("https://jarvis.example.com"))
        for host in ("localhost", "127.0.0.1", "10.0.2.2"):
            self.assertTrue(allowed.fullmatch("http://" + host))
        self.assertFalse(allowed.fullmatch("http://example.com"))


if __name__ == "__main__":
    unittest.main()
