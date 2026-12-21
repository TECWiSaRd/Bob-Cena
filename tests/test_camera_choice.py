import sys
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config  # noqa: E402
import hardware  # noqa: E402

# As the real Pi listed a Lenovo webcam: libcamera offers USB cameras too.
WEBCAM = {"Model": "Lenovo FHD Webcam Audio: Lenovo", "Id": "/base/scb/pcie@7d500000/pci@0,0/usb@0,0-1.1:1.0-17ef:4831", "Num": 0}
MODULE = {"Model": "imx219", "Id": "/base/soc/i2c0mux/i2c@1/imx219@10", "Num": 1}


class WhichCamera(unittest.TestCase):
    def open(self, cameras, source="auto"):
        opened = []

        class Picamera2:
            def __init__(self, num=0):
                opened.append(num)
                self.options = {}

            global_camera_info = staticmethod(lambda: cameras)
            create_video_configuration = configure = start = stop = close = lambda self, *a, **k: None
        fakes = {"libcamera": types.SimpleNamespace(Transform=lambda **k: None), "picamera2": types.SimpleNamespace(Picamera2=Picamera2)}
        usb = type("Usb", (), {"name": "USB camera", "__init__": lambda self, cfg: None})
        with mock.patch.dict(sys.modules, fakes), mock.patch.object(hardware, "_UsbSource", usb), \
                mock.patch.object(hardware.time, "sleep", lambda s: None):
            cam = hardware.Camera(config.CameraConfig(source=source))
        return (cam._src.name if cam._src else None), opened

    def test_a_webcam_goes_to_the_usb_code_even_though_libcamera_lists_it(self):
        self.assertEqual(self.open([WEBCAM]), ("USB camera", []))

    def test_a_camera_module_is_still_preferred(self):
        self.assertEqual(self.open([MODULE]), ("Pi camera module", [1]))
        self.assertEqual(self.open([WEBCAM, MODULE]), ("Pi camera module", [1]))

    def test_no_camera_module_falls_back(self):
        self.assertEqual(self.open([]), ("USB camera", []))
        self.assertEqual(self.open([WEBCAM], source="csi"), (None, []))


if __name__ == "__main__":
    unittest.main()
