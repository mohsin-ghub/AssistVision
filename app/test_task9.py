"""Offline Task 9 regressions using temporary meal storage."""
from datetime import date
from email.message import Message
from http.client import HTTPConnection
from io import BytesIO
from pathlib import Path
import re
import socket
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import MagicMock, Mock, patch

import cv2
import numpy as np
from werkzeug.datastructures import MultiDict

from app import create_app
import food_id
import food_memory
from plate_items import review_pair


def picture(level):
    return cv2.imencode(".jpg", np.full((160, 160, 3), level, np.uint8))[1].tobytes()


def scores(images, names, *, on_embedding=None):
    assert len(images) == 1 and len(names) == 61
    level = np.asarray(images[0]).mean()
    if on_embedding:
        vector = [.95, .31, 0] if level < 100 else [0, 0, 1]
        on_embedding(np.array(vector, np.float32), "fixture-encoder")
    values = np.zeros((1, len(names)), np.float32)
    values[0, names.index("banana")] = .09  # Exercise the uncertain-food review flow.
    return values


class CaptureTests(TestCase):
    def setUp(self):
        storage = TemporaryDirectory()
        self.addCleanup(storage.cleanup)
        self.root = Path(storage.name)
        dns = patch("socket.getaddrinfo", side_effect=AssertionError("external network"))
        dns.start()
        self.addCleanup(dns.stop)
        self.create()
        self.c.get("/")

    def create(self):
        self.app = create_app(self.root / "test.db", today=date(2026, 12, 3), meals_root=self.root / "photos")
        self.app.config.update(ANALYSE="sync", FOOD_RECOGNIZER="whole")
        self.c = self.app.test_client()

    def upload(self, mid, phase="served", level=40, rid=1, label=""):
        payload = {"meal_id": mid, "phase": phase, "resident_id": str(rid),
                   "label": label,
                   "frames": [(BytesIO(picture(level)), "food.jpg")]}
        with patch.object(food_id, "available", return_value=True), patch.object(food_id, "scores", side_effect=scores):
            self.assertEqual(self.c.post("/capture/upload", data=payload).status_code, 201)

    def esp32_response(self, media_type, status=200):
        headers = Message()
        headers["Content-Type"] = media_type
        return MagicMock(status=status, headers=headers)

    def test_esp32_stream_relays_mjpeg_and_closes_on_disconnect(self):
        page = self.c.get("/capture").text
        glasses = re.search(r'<div id="glassesSettings">(.*?)<div id="webcamSettings"', page, re.S)[1]
        webcam = re.search(r'<div id="webcamSettings"[^>]*>(.*?)</div>', page, re.S)[1]
        self.assertIn('<option value="esp32-cam">ESP32-CAM (Wi-Fi)</option>', glasses)
        self.assertIn('<option value="burst">AssistVision glasses (burst capture)</option>', glasses)
        self.assertIn('<option value="automatic">Automatic discovery</option>', glasses)
        self.assertIn('<option value="manual">Manual IP address</option>', glasses)
        self.assertIn('placeholder="192.168.4.1"', glasses)
        self.assertIn('<option value="">Default camera</option>', webcam)
        self.assertNotIn("esp32-cam", webcam)
        upstream = self.esp32_response("multipart/x-mixed-replace; boundary=cam")
        upstream.read1.side_effect = [b"\r\n--cam\r\n", TimeoutError()]
        with patch("app.HTTPConnection") as connect:
            connect.return_value.getresponse.return_value = upstream
            with self.c.post("/capture/esp32/stream", json={"ip": "192.168.4.1"}, buffered=False) as response:
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.headers["Cache-Control"], "no-store")
                self.assertEqual(next(iter(response.response)), b"\r\n--cam\r\n")
            connect.assert_called_once_with("192.168.4.1", 81, timeout=5)
            connect.return_value.request.assert_called_once_with("GET", "/stream")
            upstream.close.assert_called_once()
            connect.return_value.close.assert_called_once()

    def test_esp32_reopens_preview_and_captures_after_dashboard_navigation(self):
        self.app.config["ANALYSE"] = "off"
        jpeg = picture(40)
        address = {"ip": "192.168.1.42"}
        stream_headers = (b"HTTP/1.1 200 OK\r\n"
                          b"Content-Type: multipart/x-mixed-replace; boundary=cam\r\n"
                          b"Transfer-Encoding: chunked\r\n\r\n")
        still_headers = (b"HTTP/1.1 200 OK\r\nContent-Type: image/jpeg\r\n"
                         + f"Content-Length: {len(jpeg)}\r\n\r\n".encode())

        for visit in (1, 2):
            with self.subTest(visit=visit):
                page = self.c.get("/capture").text
                self.assertIn('window.addEventListener("pagehide", stopEsp32)', page)
                proxy_stream, camera_stream = socket.socketpair()
                proxy_still, camera_still = socket.socketpair()
                with proxy_stream, camera_stream, proxy_still, camera_still:
                    sockets = {80: proxy_still, 81: proxy_stream}

                    def connect(connection):
                        connection.sock = sockets.pop(connection.port)

                    # Leave the stream open. EOF at the fake camera must come from Flask.
                    camera_stream.sendall(stream_headers + b"5\r\n--cam\r\n")
                    camera_still.sendall(still_headers + jpeg)
                    camera_stream.settimeout(1)
                    with patch.object(HTTPConnection, "connect", connect):
                        with self.c.post("/capture/esp32/stream", json=address, buffered=False) as preview:
                            self.assertEqual(preview.status_code, 200)
                            self.assertEqual(next(iter(preview.response)), b"--cam")
                            still = self.c.post("/capture/esp32/still", json={
                                **address, "meal_id": f"esp32-visit-{visit}", "phase": "served",
                            })
                            self.assertEqual(still.status_code, 201)
                            self.assertEqual(self.c.get("/", follow_redirects=True).status_code, 200)
                        with camera_stream.makefile("rb") as request:
                            self.assertTrue(request.read().startswith(b"GET /stream HTTP/1.1\r\n"))

        self.assertEqual(len(self.c.get("/api/captures").json), 2)

    def test_esp32_connection_timeouts_identify_preview_and_still(self):
        target = {"ip": "192.168.1.42", "meal_id": "esp32-timeout", "phase": "served"}
        cases = (("stream", "/stream", "preview connection"), ("still", "/capture", "still capture"))
        for endpoint, path, operation in cases:
            with self.subTest(endpoint=endpoint), patch("app.HTTPConnection") as connect:
                connection = connect.return_value
                connection.getresponse.side_effect = TimeoutError()
                with self.assertLogs(self.app.logger, level="WARNING") as logs:
                    response = self.c.post(f"/capture/esp32/{endpoint}", json=target)
                self.assertEqual(response.status_code, 504)
                self.assertIn(operation, response.json["error"])
                self.assertIn(f"{path} timed out while waiting for response headers", logs.output[0])
                connection.close.assert_called_once()

    def test_esp32_stills_follow_pending_review_leftovers_and_nutrition(self):
        jpeg = picture(40)
        upstream = self.esp32_response("image/jpeg")
        upstream.read.return_value = jpeg
        with patch("app.HTTPConnection") as connect, patch.object(food_id, "available", return_value=True), \
                patch.object(food_id, "scores", side_effect=scores):
            connect.return_value.getresponse.return_value = upstream
            target = {"ip": "192.168.4.1", "meal_id": "esp32-meal", "label": "Rice", "resident_id": 1}
            served = self.c.post("/capture/esp32/still", json={**target, "phase": "served"})
            self.assertEqual(served.status_code, 201)
            frame, = served.json["frames"]
            with self.c.get(frame) as response:
                self.assertEqual(response.data, jpeg)
            self.assertIn("Unidentified Food – Pending Review", self.c.get("/r/1/pending-review").text)
            self.assertEqual(self.c.get("/api/records").json["total"], 0)
            cleared = self.c.post("/capture/esp32/still", json={**target, "phase": "cleared"})
            self.assertEqual(cleared.status_code, 201)
            self.assertEqual(connect.call_count, 2)
            connect.assert_called_with("192.168.4.1", 80, timeout=5)
            connect.return_value.request.assert_called_with("GET", "/capture")
        entry, = self.c.get("/api/captures").json
        self.assertEqual(entry["served"]["source"], "esp32-cam")
        self.assertEqual(entry["cleared"]["source"], "esp32-cam")
        self.assertIn("portion_review", entry)
        form = {"food_id": "legacy:rice", "grams": "120", "eaten_pct": "75"}
        self.assertEqual(self.c.post("/capture/m/esp32-meal/manual", data=form).status_code, 200)
        dashboard = self.c.get(f"/r/1/data?day={entry['served']['created'][:10]}")
        self.assertIn(frame, dashboard.text)
        self.assertEqual(dashboard.headers["X-Pending-Review-Count"], "0")
        self.assertEqual(self.c.get("/api/records").json["total"], 1)

    def test_esp32_proxy_rejects_invalid_destinations_and_redirects(self):
        with patch("app.HTTPConnection") as connect:
            for destination in ("127.0.0.1", "8.8.8.8", "169.254.169.254", "::1", "esp32.local", "192.168.1.5:81",
                                "http://192.168.1.5", "192.168.1.5/capture", "", 123):
                with self.subTest(destination=destination):
                    for endpoint in ("stream", "still"):
                        result = self.c.post(f"/capture/esp32/{endpoint}", json={"ip": destination})
                        self.assertEqual(result.status_code, 400)
            connect.assert_not_called()
            connect.return_value.getresponse.return_value = self.esp32_response("text/html", 302)
            response = self.c.post("/capture/esp32/stream", json={"ip": "10.0.0.5"})
            self.assertEqual(response.status_code, 502)
            connect.assert_called_once()
            connect.return_value.close.assert_called_once()

    def test_esp32_reports_camera_errors_without_saving_failed_capture(self):
        target = {"ip": "192.168.1.5", "meal_id": "esp32-failed", "phase": "served"}
        upstream = self.esp32_response("image/jpeg")
        with patch("app.HTTPConnection") as connect:
            camera = connect.return_value
            for error, status in ((TimeoutError(), 504), (ConnectionRefusedError(), 502)):
                camera.getresponse.side_effect = error
                response = self.c.post("/capture/esp32/still", json=target)
                self.assertEqual(response.status_code, status)
                self.assertIn("ESP32-CAM", response.json["error"])
            camera.getresponse.side_effect = None
            camera.getresponse.return_value = upstream
            upstream.read.side_effect = [TimeoutError(), b"\xff\xd8truncated"]
            for status in (504, 502):
                self.assertEqual(self.c.post("/capture/esp32/still", json=target).status_code, status)
        self.assertEqual(self.c.get("/api/captures").json, [])

    def test_pending_capture_becomes_one_logged_meal_after_confirmation(self):
        from json import loads

        self.upload("rice-sambar", label="Rice, Samber")
        entry = self.c.get("/api/captures").json[0]
        day = entry["served"]["created"][:10]
        thumb = entry["served"]["thumb"]
        dashboard_url = f"/r/1/data?day={day}"
        response = self.c.get(dashboard_url)
        page = response.text
        self.assertEqual(response.headers["X-Pending-Review-Count"], "1")
        self.assertIn('id="pendingCount" aria-live="polite"> (1)</span>', self.c.get(f"/r/1?day={day}").text)
        self.assertNotIn(thumb, page)
        self.assertEqual(self.c.get("/r/1/data?day=2000-01-01").headers["X-Pending-Review-Count"], "1")
        queue = self.c.get("/r/1/pending-review").text
        self.assertEqual(queue.count(thumb), 1)
        self.assertIn("Unidentified Food – Pending Review", queue)
        self.assertIn("/capture/m/rice-sambar?edit=1#food-editor", queue)
        self.assertIn('<div class="big">0</div><div class="muted">meals logged</div>', page)
        self.assertEqual(self.c.get("/api/records").json["total"], 0)

        detail = self.c.get("/capture/m/rice-sambar").text
        rows = loads(re.search(r'id="initialFoods"[^>]*>(.*?)<', detail)[1])
        self.assertEqual(rows, [{"id": "legacy:rice"}, {"id": "legacy:sambar"}])
        form = MultiDict([("food_id", "legacy:rice"), ("food_id", "legacy:sambar"),
                          ("grams", "120"), ("grams", "80")])
        self.assertEqual(self.c.post("/capture/m/rice-sambar/manual", data=form).status_code, 200)
        response = self.c.get(dashboard_url)
        page = response.text
        self.assertEqual(page.count(thumb), 1)
        self.assertIn("Edit entry", page)
        self.assertEqual(response.headers["X-Pending-Review-Count"], "0")
        dashboard = self.c.get(f"/r/1?day={day}").text
        self.assertIn('/r/1/pending-review?', dashboard)
        self.assertIn('Pending Review<span id="pendingCount" aria-live="polite" hidden></span>', dashboard)
        queue = self.c.get("/r/1/pending-review").text
        self.assertIn("<h1>Pending Review</h1>", queue)
        self.assertNotIn(thumb, queue)
        self.assertEqual(self.c.get("/api/records").json["total"], 1)
        self.assertEqual(self.c.get(thumb).data, picture(40))

    def test_dashboard_preserves_upload_when_analysis_fails_or_is_off(self):
        for mode in ("sync", "off"):
            with self.subTest(mode=mode):
                self.app.config["ANALYSE"] = mode
                with patch.object(food_id, "available", return_value=True), patch.object(
                    food_id, "scores", side_effect=RuntimeError("Unavailable model")
                ):
                    response = self.c.post("/capture/upload", data={"meal_id": mode, "phase": "served",
                                                                   "frames": (BytesIO(picture(40)), "meal.jpg")})
                self.assertEqual(response.status_code, 201)
                capture = next(row for row in self.c.get("/api/captures").json if row["meal_id"] == mode)
                if mode == "sync":
                    self.assertEqual(capture["analysis"]["status"], "error")
                day = capture["served"]["created"][:10]
                thumb = capture["served"]["thumb"]
                page = self.c.get(f"/r/1/pending-review?day={day}").text
                self.assertIn("Unidentified Food – Pending Review", page)
                self.assertIn(thumb, page)
                self.assertEqual(self.c.get(thumb).data, picture(40))
                self.assertEqual(self.c.get("/api/records").json["total"], 0)

    def test_incomplete_linked_capture_stays_out_of_daily_totals(self):
        self.upload("incomplete")
        capture, = self.c.get("/api/captures").json
        created = capture["served"]["created"]
        with self.app.app_context():
            self.app.record_meal(1, created, "Awaiting quantity", 100, 0, "manual", capture_id="incomplete")
        response = self.c.get(f"/r/1/data?day={created[:10]}")
        page = response.text
        self.assertEqual(response.headers["X-Pending-Review-Count"], "1")
        self.assertIn("Food Details Incomplete – Pending Review", self.c.get("/r/1/pending-review").text)
        self.assertIn('<div class="big">0</div><div class="muted">meals logged</div>', page)
        self.assertIn('<div class="big">0 g</div><div class="muted">food logged</div>', page)

    def test_mixed_capture_retry_updates_records_and_resident(self):
        image = cv2.imencode(".jpg", np.zeros((480, 240, 3), np.uint8))[1].tobytes()
        values = {"mixed": False}

        def predict(views, names):
            result = np.zeros((len(views), len(names)), np.float32)
            result[0, names.index("kootu")] = .39
            if len(views) == 2 and values["mixed"]:
                result[:, names.index("white rice with sambar")] = [.65, .76]
                result[1, names.index("white rice with kootu")] = .66
            return result

        def clusters(_image, count):
            return [{"x": 0, "y": 0, "area_cm2": 50, "method": "mat"} for _ in range(count)]

        with (patch.object(food_id, "available", return_value=True),
              patch.object(food_id, "scores", side_effect=predict),
              patch("plate_items.items_on_plate", side_effect=clusters),
              patch("plate_items.view", return_value=(np.zeros((300, 300, 3), np.uint8), "mat")),
              patch.object(food_id, "classify_regions", side_effect=lambda _, names: names)):
            response = self.c.post("/capture/upload", data={"meal_id": "mixed", "phase": "served",
                                   "frames": (BytesIO(image), "meal.jpg")})
            self.assertEqual(response.status_code, 201)
            values["mixed"] = True
            self.assertEqual(self.c.post("/capture/m/mixed/analyse").status_code, 302)
        capture, = self.c.get("/api/captures").json
        self.assertEqual(capture["resident"], "Me")
        self.assertEqual([i["name"] for i in capture["analysis"]["items"]], ["Rice", "Sambar"])
        response = self.c.get("/r/1/data?day=" + capture["served"]["created"][:10])
        page = response.text
        self.assertIn(capture["served"]["thumb"], page)
        self.assertIn("Rice, Sambar", page)
        self.assertEqual(response.headers["X-Pending-Review-Count"], "0")
        self.assertIn("Rice, Sambar", self.c.get("/records").text)

    def test_edit_capture_reuses_saved_weights_when_food_changes(self):
        self.upload("reuse-weights")
        url = "/capture/m/reuse-weights/manual"
        self.assertEqual(self.c.post(url, data={"food_id": "legacy:rice", "served_weight": "100",
                                               "remaining_weight": "24"}).status_code, 200)
        with self.app.app_context():
            db = self.app.db()
            item_id = str(db.execute("SELECT id FROM meal_items").fetchone()[0])
            original_meal = tuple(db.execute("SELECT id,served_at,capture_id FROM meals").fetchone())
        form = {"food_id": "legacy:idli", "meal_item_id": item_id}
        self.assertEqual(self.c.post(url, data={**form, "food_id": ["legacy:idli", "legacy:rice"],
                                               "meal_item_id": [item_id, ""]}).status_code, 400)
        self.assertEqual(self.c.post(url, data=form).status_code, 200)
        with self.app.app_context():
            db = self.app.db()
            self.assertEqual([tuple(row) for row in db.execute("SELECT id,served_at,capture_id FROM meals")],
                             [original_meal])
            self.assertEqual(tuple(db.execute("SELECT served_g,left_g FROM meals").fetchone()), (100, 24))
            self.assertEqual(tuple(db.execute("SELECT name,grams,quantity FROM meal_items").fetchone()),
                             ("Idli", 76, "weighed difference"))

    def test_unrecognized_capture_can_save_tea_from_full_catalog(self):
        from csv import DictWriter

        from meal_catalog import INDB_MACROS, INDB_MICROS

        catalog = self.root / "tea.csv"
        with catalog.open("w", newline="", encoding="utf-8") as file:
            writer = DictWriter(file, ["food_code", "food_name", "normalized_food_name",
                                       *INDB_MACROS.values(), *INDB_MICROS])
            writer.writeheader()
            writer.writerow({"food_code": "TEA", "food_name": "Hot tea (Garam Chai)",
                             "normalized_food_name": "garam_chai", "energy_kcal": 30})
        self.app.config["INDB"] = str(catalog)
        self.upload("tea-photo")
        entry = "/capture/m/tea-photo"
        photo = "/capture/meals/tea-photo/served/frame_00.jpg"
        page = self.c.get(entry).text
        self.assertIn("Hot tea (Garam Chai)", page)
        self.assertIn('data-estimate="/capture/m/tea-photo/portion-estimate"', page)
        self.assertIn(entry + "?edit=1#food-editor", self.c.get("/capture").text)

        draft = self.c.post(entry + "/manual", data={"food_id": "indb:TEA", "save_draft": "yes"})
        self.assertEqual(draft.status_code, 200)
        self.assertIn("The photo and your food choices are saved", self.c.get(entry).text)
        confident = np.zeros((1, 61), np.float32)
        confident[0, 0] = .95
        with patch.object(food_id, "available", return_value=True), patch.object(food_id, "scores", return_value=confident):
            self.assertEqual(self.c.post(entry + "/analyse").status_code, 302)
        self.assertEqual(self.c.get("/api/records").json["total"], 0)

        saved = self.c.post(entry + "/manual", data={"food_id": "indb:TEA", "grams": "100"})
        self.assertEqual(saved.json["location"], entry)
        self.assertEqual(self.c.get(photo).data, picture(40))
        self.assertIn('<details class="capture-food-editor" open>', self.c.get(entry + "?edit=1").text)
        self.assertIn("Hot tea (Garam Chai)", self.c.get("/records").text)

    def test_photo_portion_can_be_saved_as_fully_consumed(self):
        self.upload("photo-estimate")
        with patch("plate_items.items_on_plate", return_value=[{"area_cm2": 50, "method": "plate"}]):
            estimate = self.c.get("/capture/m/photo-estimate/portion-estimate?food_id=legacy:rice").json
        self.assertEqual(estimate, {"grams": 70, "method": "plate"})
        form = {"food_id": "legacy:rice", "served_weight": "70", "grams": "70", "portion_basis": "plate"}
        self.assertEqual(self.c.post("/capture/m/photo-estimate/manual", data=form).status_code, 200)
        with self.app.app_context():
            db = self.app.db()
            self.assertEqual(tuple(db.execute("SELECT served_g,left_g FROM meals").fetchone()), (70, 0))
            self.assertEqual(db.execute("SELECT quantity FROM meal_items").fetchone()[0], "plate")

    def test_focused_recognition_uses_typical_serving_for_unscaled_photo(self):
        jpeg = cv2.imencode(".jpg", np.zeros((480, 640, 3), np.uint8))[1].tobytes()

        def predict(images, names):
            result = np.zeros((len(images), len(names)), np.float32)
            result[0, names.index("apple")] = .338 if len(images) > 1 else .036
            return result

        with patch.object(food_id, "available", return_value=True), patch.object(food_id, "scores", side_effect=predict):
            result = self.c.post("/capture/upload", data={"meal_id": "apple", "phase": "served",
                                 "frames": (BytesIO(jpeg), "apple.jpg")})
        self.assertEqual(result.status_code, 201)
        capture, = self.c.get("/api/captures").json
        self.assertEqual(capture["analysis"]["status"], "done")
        self.assertEqual(capture["analysis"]["foods"], [{"name": "apple", "score": .338}])
        self.assertEqual(capture["analysis"]["grams"], 150)
        self.assertEqual(capture["analysis"]["items"][0]["quantity"], "serving")
        self.assertEqual(self.c.get("/api/records").json["total"], 1)
        self.assertEqual(self.c.get("/capture/m/apple/portion-estimate?food_id=legacy:apple").json, {"grams": None})
        self.assertIn("typical serving", self.c.get("/capture/m/apple").text)
        self.assertNotIn("Review capture", self.c.get("/r/1/pending-review").text)

    def test_whole_apple_uses_marker_without_plate(self):
        def photo(marker_px):
            # The synthetic apple silhouette measures 8 cm across by 7 cm high.
            frame = np.full((4 * marker_px, 6 * marker_px, 3), 245, np.uint8)
            dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
            marker = cv2.aruco.generateImageMarker(dictionary, 2, marker_px)
            frame[marker_px:2 * marker_px, marker_px:2 * marker_px] = marker[:, :, None]
            cv2.ellipse(frame, (4 * marker_px, 3 * marker_px // 2),
                        (round(.8 * marker_px), round(.7 * marker_px)), 0, 0, 360, (25, 45, 185), -1)
            return cv2.imencode(".jpg", frame)[1].tobytes()

        def predict(images, names):
            output = np.zeros((len(images), len(names)), np.float32)
            output[:, names.index("apple")] = .90
            return output

        for meal_id, pixels, mode in (("auto-apple", 100, "sync"), ("manual-apple", 160, "off")):
            self.app.config["ANALYSE"] = mode
            with patch.object(food_id, "available", return_value=True), patch.object(food_id, "scores", side_effect=predict):
                upload = self.c.post("/capture/upload", data={"meal_id": meal_id, "phase": "served",
                                     "frames": (BytesIO(photo(pixels)), "apple.jpg")})
            self.assertEqual(upload.status_code, 201)
            portion = self.c.get(f"/capture/m/{meal_id}/portion-estimate?food_id=legacy:apple").json
            self.assertEqual(portion["method"], "apple marker")
            self.assertAlmostEqual(portion["grams"], 190, delta=10)
            if mode == "off":
                weight = str(portion["grams"])
                self.assertEqual(self.c.post(f"/capture/m/{meal_id}/manual", data={"food_id": "legacy:apple",
                    "served_weight": weight, "grams": weight, "portion_basis": portion["method"]}).status_code, 200)
            else:
                analysis = next(row["analysis"] for row in self.c.get("/api/captures").json if row["meal_id"] == meal_id)
                self.assertEqual((analysis["status"], analysis["grams"]), ("done", portion["grams"]))
            self.assertIn("estimated (50 mm marker)", self.c.get(f"/capture/m/{meal_id}").text)

    def test_overhead_marker_estimates_catalog_foods_without_plate(self):
        marker = cv2.aruco.generateImageMarker(cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50), 3, 101)

        def photo(*portions):
            frame = np.full((450, 650, 3), 65, np.uint8)
            frame[150:251, 50:151] = marker[:, :, None]
            for left, top, right, bottom, color in portions:
                cv2.rectangle(frame, (left, top), (right, bottom), color, -1)
            return cv2.imencode(".jpg", frame)[1].tobytes()

        rice = (225, 95, 425, 195, (235, 235, 235))  # 50 cm², about 70 g
        banana = (250, 245, 450, 345, (5, 195, 240))
        touching = (250, 195, 450, 345, (5, 195, 240))

        def upload(meal_id, jpeg, phase="served"):
            response = self.c.post("/capture/upload", data={"meal_id": meal_id, "phase": phase,
                                   "frames": (BytesIO(jpeg), "food.jpg")})
            self.assertEqual(response.status_code, 201)

        self.app.config["ANALYSE"] = "off"
        upload("single-marker", photo(rice))
        url = "/capture/m/single-marker/portion-estimate"
        self.assertEqual(self.c.get(url, query_string={"food_id": "legacy:rice"}).json,
                         {"grams": 70, "method": "overhead marker"})
        self.assertEqual(self.c.get(url, query_string={"food_id": "legacy:dragon fruit"}).json, {"grams": None})

        def predict(images, names):
            output = np.zeros((len(images), len(names)), np.float32)
            output[:, names.index("rice")] = .99
            output[:, names.index("banana")] = .88
            return output

        self.app.config["ANALYSE"] = "sync"
        with (patch.object(food_id, "available", return_value=True),
              patch.object(food_id, "scores", side_effect=predict),
              patch.object(food_id, "classify_regions", side_effect=lambda images, _: [
                  "rice" if abs(int(image[5, 5, 0]) - int(image[5, 5, 2])) < 20 else "banana"
                  for image in images
              ])):
            upload("separate", photo(rice, banana))
            upload("touching", photo(rice, touching))
        entries = {row["meal_id"]: row["analysis"] for row in self.c.get("/api/captures").json}
        self.assertEqual(entries["separate"]["status"], "done")
        self.assertEqual(entries["separate"]["method"], "overhead marker")
        self.assertEqual([item["name"] for item in entries["separate"]["items"]], ["Rice", "Banana"])
        self.assertEqual(entries["separate"]["items"][0]["grams"], 70)
        self.assertEqual(entries["touching"]["status"], "done")
        self.assertEqual(entries["touching"]["method"], "serving")
        self.assertTrue(all(item["quantity"] == "serving" for item in entries["touching"]["items"]))

        upload("single-marker", photo((225, 95, 325, 195, rice[-1])), phase="cleared")
        entry = next(row for row in self.c.get("/api/captures").json if row["meal_id"] == "single-marker")
        self.assertEqual(entry["portion_review"]["method"], "overhead marker")
        self.assertAlmostEqual(entry["portion_review"]["remaining_pct"], 50, delta=1)

    def test_backup_before_task9_schema_change(self):
        with self.app.app_context():
            d = self.app.db()
            d.execute("DROP TABLE food_memory")
            d.execute("DROP TABLE capture_reviews")
            d.commit()
        self.create()
        self.assertEqual(self.c.get("/r/1").status_code, 200)
        backup, = self.root.glob("*.pre-task9-*.bak")
        d = sqlite3.connect(backup)
        try:
            self.assertEqual(d.execute("SELECT name FROM residents WHERE id=1").fetchone(), ("Me",))
            self.assertIsNone(d.execute("SELECT 1 FROM sqlite_master WHERE name = 'food_memory'").fetchone())
        finally:
            d.close()

    def test_portion_review_draft_empty_and_corrections(self):
        self.upload("meal")
        url = "/capture/m/meal/manual"
        self.assertIn(b"Add a leftovers photo", self.c.get("/capture/m/meal").data)
        self.assertEqual(self.c.post(url, data={"food_id": "legacy:banana", "served_weight": "100",
                                               "save_draft": "yes"}).status_code, 200)
        self.assertEqual(self.c.get("/api/records").json["total"], 0)
        self.upload("meal", "cleared")
        self.assertIn(b"Photo estimate uncertain", self.c.get("/capture/m/meal").data)
        self.assertEqual(self.c.post("/capture/m/meal/empty/cleared", data={"empty": "yes"}).status_code, 302)
        self.assertIn(b"accounting for discarded food", self.c.get("/capture/m/meal").data)
        self.assertEqual(self.c.get("/api/records").json["total"], 0)
        self.assertEqual(self.c.post("/capture/m/meal/empty/cleared", data={"empty": "no"}).status_code, 302)
        self.assertEqual(self.c.post(url, data={"food_id": "legacy:banana", "served_weight": "100",
                                               "remaining_weight": "101"}).status_code, 400)
        self.assertEqual(self.c.post(url, data={"food_id": "legacy:banana", "grams": "-3"}).status_code, 400)
        self.assertEqual(self.c.post(url, data={"food_id": "legacy:banana", "served_weight": "100",
                                               "remaining_weight": "100"}).status_code, 200)
        with self.app.app_context():
            db = self.app.db()
            mid = db.execute("SELECT id FROM meals").fetchone()[0]
            self.assertEqual(tuple(db.execute("SELECT grams,kcal FROM meal_items").fetchone()), (0, 0))
        values = MultiDict([("food_id", "legacy:banana"), ("food_id", "legacy:idli"),
                            ("served_weight", "100"), ("served_weight", "80"),
                            ("remaining_weight", "40"), ("remaining_weight", "0"),
                            ("grams", ""), ("grams", "50")])
        self.assertEqual(self.c.post(url, data=values).status_code, 400)
        values.setlist("remaining_weight", ["40", "30"])
        self.assertEqual(self.c.post(url, data=values).status_code, 200)
        with self.app.app_context():
            db = self.app.db()
            self.assertEqual([tuple(row) for row in db.execute("SELECT id,served_g,left_g FROM meals")],
                             [(mid, 180, 70)])
            self.assertEqual([tuple(row) for row in db.execute("SELECT grams,kcal FROM meal_items ORDER BY id")],
                             [(60, 53.4), (50, 72.5)])
        response = self.c.get("/capture/meals/meal/cleared/frame_00.jpg")
        try:
            self.assertEqual(response.data, picture(40))
        finally:
            response.close()
        self.upload("empty")
        self.assertEqual(self.c.post("/capture/m/empty/empty/served", data={"empty": "yes"}).status_code, 302)
        self.assertEqual(self.c.post("/capture/m/empty/manual", data={"food_id": "legacy:banana", "grams": "20"}).status_code, 400)

    def test_memory_opt_in_restart_duplicate_correction_and_resident_isolation(self):
        self.upload("reference", level=25)
        self.upload("duplicate", level=25)
        self.upload("query", level=60)
        self.assertNotIn(b"Personalized suggestions", self.c.get("/capture/m/query").data)
        tensor = Mock()
        tensor.__getitem__ = Mock(return_value=tensor)
        tensor.cpu.return_value = tensor
        tensor.numpy.return_value = np.array([1, 0, 0], np.float32)
        custom = self.c.post("/api/custom-foods", data={"name": "Test puttu", "serving_g": "100", "kcal": "80"}).json["id"]
        data = {"food_id": custom, "grams": "100", "remember_food": "yes"}
        with patch.object(food_id, "image_embeddings", return_value=tensor), patch.object(
            food_id, "embedding_key", return_value="fixture-encoder"
        ):
            for name in ("reference", "duplicate"):
                self.assertEqual(self.c.post(f"/capture/m/{name}/manual", data=data).status_code, 200)
            multi = MultiDict([("food_id", custom), ("food_id", "legacy:idli"), ("grams", "50"), ("grams", "50"),
                               ("remember_food", "yes")])
            self.assertEqual(self.c.post("/capture/m/query/manual", data=multi).status_code, 400)
        self.create()
        self.upload("different-image", level=60)
        self.upload("weak-match", level=130)
        self.assertTrue(b"Personalized suggestions from confirmed photos" in self.c.get("/capture/m/different-image").data)
        self.assertNotIn(b"Personalized suggestions from confirmed photos", self.c.get("/capture/m/weak-match").data)
        with self.app.app_context():
            db = self.app.db()
            self.assertEqual([row[0] for row in db.execute("SELECT capture_id FROM food_memory")], ["reference"])
            self.assertIsNone(db.execute("SELECT id FROM meals WHERE capture_id='different-image'").fetchone())
            db.execute("INSERT INTO residents (id,name) VALUES (2,'Other')")
            db.commit()
        self.upload("other-resident", level=61, rid=2)
        self.assertNotIn(b"Personalized suggestions from confirmed photos", self.c.get("/capture/m/other-resident").data)
        self.assertEqual(self.c.post("/r/2/food-memory", data={"capture_id": "reference"}).status_code, 302)
        self.assertIn(b"Test puttu", self.c.get("/r/1/food-memory").data)
        self.assertEqual(self.c.post("/capture/m/reference/manual", data={"food_id": "legacy:idli", "grams": "70"}).status_code, 200)
        self.assertNotIn(b"Test puttu", self.c.get("/r/1/food-memory").data)
        self.assertGreater(food_memory.MIN_SIMILARITY, .8)

    def test_image_review_quality_and_scale_normalization(self):
        def plate(radius, food_radius, centre=(200, 200)):
            image = np.full((400, 400, 3), 20, dtype=np.uint8)
            cv2.circle(image, centre, radius, (230, 230, 230), -1)
            if food_radius:
                cv2.circle(image, centre, food_radius, (33, 85, 190), -1)
            return image

        served = plate(155, 64)
        after = plate(120, 35, (190, 185))
        result = review_pair(served, after)
        self.assertEqual(result["status"], "estimated", result)
        self.assertLess(result["remaining_pct"], result["area_remaining_pct"])
        self.assertEqual(review_pair(served, plate(155, 90))["status"], "uncertain")
        self.assertEqual(review_pair(served, plate(155, 0))["status"], "uncertain")
        self.upload("estimated")
        with self.app.app_context():
            import json
            db = self.app.db()
            db.execute("UPDATE capture_reviews SET estimate = ? WHERE meal_id = ?",
                       (json.dumps({"status": "estimated", "remaining_pct": 40, "area_remaining_pct": 54}), "estimated"))
            db.commit()
        data = {"food_id": "legacy:banana", "served_weight": "100", "use_image_portion": "yes", "grams": ""}
        self.assertEqual(self.c.post("/capture/m/estimated/manual", data=data).status_code, 200)
        with self.app.app_context():
            row = self.app.db().execute("SELECT grams,kcal,quantity FROM meal_items").fetchone()
            self.assertEqual(tuple(row), (60, 53.4, "image estimate"))


if __name__ == "__main__":
    main()
