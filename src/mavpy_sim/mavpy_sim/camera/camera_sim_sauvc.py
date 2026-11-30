#!/usr/bin/env python3
"""
Jalankan:
  ros2 run mavpy camera_sim_sauvc
  ros2 run mavpy camera_sim_sauvc --ros-args -p show_window:=false
  # klik kiri di jendela debug = cetak HSV piksel (untuk kalibrasi)
"""
import rclpy
from rclpy.node import Node
from sensor_msgs.msg import Image
from cv_bridge import CvBridge
import cv2
import numpy as np
from orca_msgs_sim.msg import OrcaVision

WINDOW_NAME = 'Sim SAUVC Detection'

class CameraSimSauvc(Node):
    def __init__(self):
        super().__init__('camera_sim_sauvc')

        # ---------------- parameter umum ----------------
        self.declare_parameter('image_topic', '/camera/image_raw')
        self.declare_parameter('show_window', True)
        self.declare_parameter('use_fog_filter', False)
        self.declare_parameter('fog_rgb', [0.12, 0.48, 0.65])
        self.declare_parameter('fog_tol_hsv', [6, 45, 30])
        self.declare_parameter('max_blob_ratio', 0.5)

        # ---------------- rentang HSV (dari warna albedo di world) ----------------
        self.declare_parameter('obs_lo', [6, 130, 70])
        self.declare_parameter('obs_hi', [21, 255, 255])
        self.declare_parameter('gate_r1_lo', [0, 130, 50])
        self.declare_parameter('gate_r1_hi', [6, 255, 255])
        self.declare_parameter('gate_r2_lo', [172, 130, 50])
        self.declare_parameter('gate_r2_hi', [180, 255, 255])
        self.declare_parameter('gate_g_lo', [50, 130, 50])
        self.declare_parameter('gate_g_hi', [80, 255, 255])
        self.declare_parameter('red_fl1_lo', [0, 130, 60])
        self.declare_parameter('red_fl1_hi', [6, 255, 255])
        self.declare_parameter('red_fl2_lo', [172, 130, 60])
        self.declare_parameter('red_fl2_hi', [180, 255, 255])
        self.declare_parameter('yel_lo', [22, 130, 70])
        self.declare_parameter('yel_hi', [35, 255, 255])
        self.declare_parameter('blu_fl_lo', [98, 150, 60])
        self.declare_parameter('blu_fl_hi', [120, 255, 255])
        self.declare_parameter('bkt_lo', [98, 150, 60])
        self.declare_parameter('bkt_hi', [120, 255, 255])
        self.declare_parameter('qual_lo', [6, 130, 70])
        self.declare_parameter('qual_hi', [21, 255, 255])

        # ---------------- filter bentuk (piksel) ----------------
        self.declare_parameter('flare_min_h', 14)           # tinggi minimum flare tipis
        self.declare_parameter('flare_min_aspect', 12.0)     # tinggi/lebar
        self.declare_parameter('obs_min_h', 20)
        self.declare_parameter('obs_min_aspect', 3.0)
        self.declare_parameter('obs_max_aspect', 16.0)      # tiang gate kualifikasi lebih tipis (aspek ~32)
        self.declare_parameter('post_min_h', 18)
        self.declare_parameter('post_min_aspect', 8.0)
        self.declare_parameter('gate_require_bar', False)   # True: palang hitam wajib terlihat
        self.declare_parameter('bucket_min_area', 60)
        self.declare_parameter('bucket_min_ratio', 0.8)     # lebar/tinggi
        self.declare_parameter('bucket_max_ratio', 4.0)
        self.declare_parameter('bucket_need_green', True)    # bucket berdiri di atas matras hijau
        self.declare_parameter('bucket_green_min', 0.25)     # porsi piksel hijau di sekeliling bucket

        g = lambda n: self.get_parameter(n).value
        arr = lambda n: np.array([int(v) for v in g(n)], dtype=np.uint8)

        self.show_window = bool(g('show_window'))
        self.use_fog_filter = bool(g('use_fog_filter'))
        self.max_blob_ratio = float(g('max_blob_ratio'))
        self.flare_min_h = int(g('flare_min_h'))
        self.flare_min_aspect = float(g('flare_min_aspect'))
        self.obs_min_h = int(g('obs_min_h'))
        self.obs_min_aspect = float(g('obs_min_aspect'))
        self.obs_max_aspect = float(g('obs_max_aspect'))
        self.post_min_h = int(g('post_min_h'))
        self.post_min_aspect = float(g('post_min_aspect'))
        self.gate_require_bar = bool(g('gate_require_bar'))
        self.bucket_min_area = int(g('bucket_min_area'))
        self.bucket_min_ratio = float(g('bucket_min_ratio'))
        self.bucket_max_ratio = float(g('bucket_max_ratio'))
        self.bucket_need_green = bool(g('bucket_need_green'))
        self.bucket_green_min = float(g('bucket_green_min'))
        self.flare_close_h = 9
        self.thin_scales = (3, 5, 9)                          # lebar maksimum garis tipis (px): flare d=1.6 cm <= 8 px pada 0.8 m

        self.OBS_LO, self.OBS_HI = arr('obs_lo'), arr('obs_hi')
        self.GATE_R1_LO, self.GATE_R1_HI = arr('gate_r1_lo'), arr('gate_r1_hi')
        self.GATE_R2_LO, self.GATE_R2_HI = arr('gate_r2_lo'), arr('gate_r2_hi')
        self.GATE_G_LO, self.GATE_G_HI = arr('gate_g_lo'), arr('gate_g_hi')
        self.RED_FL1_LO, self.RED_FL1_HI = arr('red_fl1_lo'), arr('red_fl1_hi')
        self.RED_FL2_LO, self.RED_FL2_HI = arr('red_fl2_lo'), arr('red_fl2_hi')
        self.YEL_LO, self.YEL_HI = arr('yel_lo'), arr('yel_hi')
        self.BLU_FL_LO, self.BLU_FL_HI = arr('blu_fl_lo'), arr('blu_fl_hi')
        self.BKT_LO, self.BKT_HI = arr('bkt_lo'), arr('bkt_hi')
        self.QUAL_LO, self.QUAL_HI = arr('qual_lo'), arr('qual_hi')

        r, gr, b = [float(v) for v in g('fog_rgb')]
        fog_bgr = np.uint8([[[round(b * 255), round(gr * 255), round(r * 255)]]])
        self.FOG_HSV = cv2.cvtColor(fog_bgr, cv2.COLOR_BGR2HSV)[0, 0].astype(int)
        self.FOG_TOL = np.array([int(v) for v in g('fog_tol_hsv')], dtype=int)

        self.bridge = CvBridge()
        self.sub = self.create_subscription(Image, str(g('image_topic')), self.image_callback, 10)

        self.pub_obstacle = self.create_publisher(OrcaVision, '/vision/orange_flare', 10)
        self.pub_gate = self.create_publisher(OrcaVision, '/vision/gate_final', 10)
        self.pub_red_flare = self.create_publisher(OrcaVision, '/vision/red_flare', 10)
        self.pub_yellow_flare = self.create_publisher(OrcaVision, '/vision/yellow_flare', 10)
        self.pub_blue_flare = self.create_publisher(OrcaVision, '/vision/blue_flare', 10)
        self.pub_bucket_blue = self.create_publisher(OrcaVision, '/vision/bucket_blue', 10)
        self.pub_qual_gate = self.create_publisher(OrcaVision, '/vision/qualification_gate', 10)

        self.last_hsv = None
        self._mouse_ready = False
        self.get_logger().info('Camera SAUVC SIM Node Started')

    # ------------------------------------------------------------------
    #  pesan
    # ------------------------------------------------------------------
    def _empty_msg(self, class_name):
        msg = OrcaVision()
        msg.detected = False
        msg.class_name = class_name
        msg.confidence = 0.0
        msg.center_x = 0.0
        msg.center_y = 0.0
        msg.center_x_norm = 0.0
        msg.bbox_width = 0.0
        msg.bbox_height = 0.0
        msg.bbox_area_ratio = 0.0
        msg.distance = 0.0
        return msg

    def _fill_msg(self, msg, box, frame_w, frame_h, confidence=1.0):
        fx, fy, fw, fh = box['x'], box['y'], box['w'], box['h']
        frame_cx = frame_w / 2.0
        frame_cy = frame_h / 2.0
        cx = fx + fw / 2.0
        cy = fy + fh / 2.0
        dx = cx - frame_cx
        dy = cy - frame_cy
        msg.detected = True
        msg.confidence = float(confidence)
        msg.center_x = float(cx)
        msg.center_y = float(cy)
        msg.center_x_norm = float(dx / (frame_w / 2.0))
        msg.bbox_width = float(fw)
        msg.bbox_height = float(fh)
        msg.bbox_area_ratio = float((fw * fh) / (frame_w * frame_h))
        msg.distance = float(np.sqrt(dx**2 + dy**2) / np.sqrt(frame_w**2 + frame_h**2))
        return msg, (int(cx), int(cy)), (int(dx), int(dy))

    # ------------------------------------------------------------------
    #  utilitas mask
    # ------------------------------------------------------------------
    def _clean(self, mask, k=3):
        """Pembersih umum: closing lalu opening kecil (untuk benda yang cukup besar)."""
        kernel = np.ones((k, k), np.uint8)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
        return mask

    def _vclean(self, mask, close_h=9, open_h=5, bridge_h=0):
        """Pembersih VERTIKAL untuk tiang tipis (1-6 px): sambung putus vertikal, buang noise pendek.
        bridge_h > 0: setelah noise pendek dibuang, sambung lagi potongan yang terpisah <= bridge_h
        (mis. flare yang terpotong garis jalur)."""
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((close_h, 1), np.uint8))
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((open_h, 1), np.uint8))
        if bridge_h:
            mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((bridge_h, 1), np.uint8))
        return mask

    def _dilate_mask(self, mask, px=20):
        kernel = np.ones((px, px), np.uint8)
        return cv2.dilate(mask, kernel, iterations=1)

    def _exclude(self, mask, *exclude_masks, px=11):
        result = mask.copy()
        for ex in exclude_masks:
            if ex is not None:
                result = cv2.bitwise_and(result, cv2.bitwise_not(self._dilate_mask(ex, px)))
        return result

    def _exclude_box(self, mask, box, margin=2):
        """Hapus piksel di dalam satu kotak {'x','y','w','h'} (+margin kecil), mis. tiang merah gate."""
        if box is None:
            return mask
        out = mask.copy()
        x1, y1 = box['x'], box['y']
        x2, y2 = x1 + box['w'], y1 + box['h']
        out[max(0, y1 - margin):y2 + margin + 1, max(0, x1 - margin):x2 + margin + 1] = 0
        return out

    def _merge(self, mask, iterations=1):
        kernel = np.ones((5, 5), np.uint8)
        merged = cv2.dilate(mask, kernel, iterations=iterations)
        merged = cv2.erode(merged, kernel, iterations=iterations)
        return merged

    def _fog_mask(self, hsv):
        lo = np.clip(self.FOG_HSV - self.FOG_TOL, 0, 255).astype(np.uint8)
        hi = np.clip(self.FOG_HSV + self.FOG_TOL, 0, 255).astype(np.uint8)
        return cv2.inRange(hsv, lo, hi)

    def _remove_fog(self, mask, hsv):
        if not self.use_fog_filter:
            return mask
        return cv2.bitwise_and(mask, cv2.bitwise_not(self._fog_mask(hsv)))

    def _too_big(self, mask, w, h):
        return (w * h) > self.max_blob_ratio * mask.shape[0] * mask.shape[1]

    # ------------------------------------------------------------------
    #  pemilihan blob
    # ------------------------------------------------------------------
    def _components(self, mask):
        if cv2.countNonZero(mask) == 0:                    # mask kosong: tidak perlu analisis komponen
            return []
        n, _, stats, cents = cv2.connectedComponentsWithStats(mask, connectivity=8)
        out = []
        for i in range(1, n):
            x, y, w, h, area = (int(v) for v in stats[i])
            out.append({'x': x, 'y': y, 'w': w, 'h': h, 'area': area,
                        'fill': area / float(max(w * h, 1)), 'cx': float(cents[i][0])})
        return out

    def _vertical_boxes(self, mask, min_h, min_aspect, max_aspect=1e9, min_fill=0.4, min_area=5):
        """Blob 'tiang': tinggi >= min_h, tinggi/lebar dalam [min_aspect, max_aspect], berisi cukup padat."""
        boxes = []
        for c in self._components(mask):
            if c['h'] < min_h or c['area'] < min_area:
                continue
            if self._too_big(mask, c['w'], c['h']):
                continue
            aspect = c['h'] / float(max(c['w'], 1))
            if aspect < min_aspect or aspect > max_aspect or c['fill'] < min_fill:
                continue
            boxes.append(c)
        return boxes

    def _best_vertical(self, mask, min_area=5, min_h=14, min_aspect=6.0, max_aspect=1e9, min_fill=0.4):
        boxes = self._vertical_boxes(mask, min_h, min_aspect, max_aspect, min_fill, min_area)
        return max(boxes, key=lambda b: b['area']) if boxes else None

    def _best_blob(self, mask, min_area=60):
        """Blob kompak (bucket): lebar/tinggi wajar, cukup padat. Pita lebar (jalur lantai) dan
        garis diagonal berisi rendah ditolak."""
        merged = self._merge(mask)
        best = None
        for c in self._components(merged):
            if c['area'] < min_area or self._too_big(mask, c['w'], c['h']):
                continue
            ratio = c['w'] / float(max(c['h'], 1))
            if ratio < self.bucket_min_ratio or ratio > self.bucket_max_ratio or c['fill'] < 0.45:
                continue
            if best is None or c['area'] > best['area']:
                best = c
        return best

    # ------------------------------------------------------------------
    #  mask warna mentah
    # ------------------------------------------------------------------
    def _raw_obstacle(self, hsv):
        return self._vclean(cv2.inRange(hsv, self.OBS_LO, self.OBS_HI), 7, 3)

    def _raw_gate_red(self, hsv):
        m1 = cv2.inRange(hsv, self.GATE_R1_LO, self.GATE_R1_HI)
        m2 = cv2.inRange(hsv, self.GATE_R2_LO, self.GATE_R2_HI)
        return cv2.bitwise_or(m1, m2)

    def _raw_gate_green(self, hsv):
        return cv2.inRange(hsv, self.GATE_G_LO, self.GATE_G_HI)

    def _raw_red_flare(self, hsv):
        m1 = cv2.inRange(hsv, self.RED_FL1_LO, self.RED_FL1_HI)
        m2 = cv2.inRange(hsv, self.RED_FL2_LO, self.RED_FL2_HI)
        return cv2.bitwise_or(m1, m2)

    def _raw_yellow_flare(self, hsv):
        return cv2.inRange(hsv, self.YEL_LO, self.YEL_HI)

    def _raw_blue_flare(self, hsv):
        m = cv2.inRange(hsv, self.BLU_FL_LO, self.BLU_FL_HI)
        return self._remove_fog(m, hsv)

    def _raw_bucket_blue(self, hsv):
        m = cv2.inRange(hsv, self.BKT_LO, self.BKT_HI)
        return self._clean(self._remove_fog(m, hsv))

    def _raw_qual(self, hsv):
        return self._vclean(cv2.inRange(hsv, self.QUAL_LO, self.QUAL_HI))

    # ------------------------------------------------------------------
    #  detektor per objek
    # ------------------------------------------------------------------
    def _find_bar(self, hsv, left, right):
        """Palang hitam di ujung atas tiang (kontras kuat terhadap air/dinding yang terang)."""
        h_mean = 0.5 * (left['h'] + right['h'])
        top = min(left['y'], right['y'])
        margin = max(3, int(max(left['w'], right['w'])))
        x0, x1 = int(min(left['cx'], right['cx'])) + margin, int(max(left['cx'], right['cx'])) - margin
        if x1 - x0 < 4 or top <= 0:
            return None
        pad = max(5, int(0.12 * h_mean))
        y0, y1 = max(0, top - pad), min(hsv.shape[0], top + pad + 1)
        dark = hsv[y0:y1, x0:x1, 2] < 60
        frac = dark.mean(axis=1) if dark.size else np.zeros(1)
        k = int(np.argmax(frac))
        return y0 + k if frac[k] >= 0.5 else None

    def detect_gate_final(self, hsv):
        """Gate utama: tiang kiri bergaris merah + tiang kanan bergaris hijau (+ palang hitam)."""
        mask_red = self._raw_gate_red(hsv)
        mask_green = self._raw_gate_green(hsv)
        # garis dipisahkan bagian hitam 10 cm -> closing vertikal besar agar satu tiang = satu blob
        vr = cv2.morphologyEx(mask_red, cv2.MORPH_CLOSE, np.ones((41, 1), np.uint8))
        vg = cv2.morphologyEx(mask_green, cv2.MORPH_CLOSE, np.ones((41, 1), np.uint8))
        vr = cv2.morphologyEx(vr, cv2.MORPH_OPEN, np.ones((5, 1), np.uint8))
        vg = cv2.morphologyEx(vg, cv2.MORPH_OPEN, np.ones((5, 1), np.uint8))
        reds = self._vertical_boxes(vr, self.post_min_h, self.post_min_aspect, min_fill=0.4)
        greens = self._vertical_boxes(vg, self.post_min_h, self.post_min_aspect, min_fill=0.4)
        mask_vis = cv2.bitwise_or(vr, vg)

        best = None
        for r in reds:
            for gr in greens:
                sep = abs(r['cx'] - gr['cx'])
                h_mean = 0.5 * (r['h'] + gr['h'])
                ratio = sep / h_mean                       # frontal: 1.54 / 1.4 = 1.1
                if not (0.25 <= ratio <= 1.7):
                    continue
                h_ratio = min(r['h'], gr['h']) / float(max(r['h'], gr['h']))
                if h_ratio < 0.6:
                    continue
                if abs(r['y'] - gr['y']) > 0.35 * h_mean:
                    continue
                left, right = (r, gr) if r['cx'] < gr['cx'] else (gr, r)
                bar = self._find_bar(hsv, left, right)
                score = h_ratio + (1.0 if bar is not None else 0.0) - abs(ratio - 1.1) * 0.3
                if best is None or score > best[0]:
                    best = (score, r, gr, bar)
        if best is None or (self.gate_require_bar and best[3] is None):
            return None, mask_vis, mask_red, mask_green
        _, r, gr, bar = best
        return {'red_post': r, 'green_post': gr, 'bar_row': bar}, mask_vis, mask_red, mask_green

    def _gate_bbox(self, gate_result):
        r, gr, bar = gate_result['red_post'], gate_result['green_post'], gate_result['bar_row']
        x1 = min(r['x'], gr['x'])
        x2 = max(r['x'] + r['w'], gr['x'] + gr['w'])
        y1 = min(r['y'], gr['y'])
        if bar is not None:
            y1 = min(y1, bar)
        y2 = max(r['y'] + r['h'], gr['y'] + gr['h'])
        return int(x1), int(y1), int(x2), int(y2)

    def _build_gate_msg(self, gate_result, frame_w, frame_h):
        msg = self._empty_msg("gate_final")
        if gate_result is None:
            return msg
        x1, y1, x2, y2 = self._gate_bbox(gate_result)
        box = {'x': x1, 'y': y1, 'w': x2 - x1, 'h': y2 - y1}
        conf = 1.0 if gate_result['bar_row'] is not None else 0.7
        msg, _, _ = self._fill_msg(msg, box, frame_w, frame_h, confidence=conf)
        return msg

    def detect_obstacle(self, hsv):
        mask = self._raw_obstacle(hsv)
        return self._best_vertical(mask, min_h=self.obs_min_h, min_aspect=self.obs_min_aspect,
                                   max_aspect=self.obs_max_aspect, min_fill=0.5, min_area=40), mask

    def detect_qualification_gate(self, hsv, mask_obs=None):
        """Gate kualifikasi: dua tiang oranye tipis (aspek ~30) berpasangan; pilih yang paling dekat tengah frame."""
        mask = self._raw_qual(hsv)
        posts = self._vertical_boxes(mask, self.post_min_h, max(self.obs_max_aspect, 16.0), min_fill=0.4)
        best = None
        w = mask.shape[1]
        for a in range(len(posts)):
            for b in range(a + 1, len(posts)):
                p, q = posts[a], posts[b]
                h_mean = 0.5 * (p['h'] + q['h'])
                ratio = abs(p['cx'] - q['cx']) / h_mean    # frontal: 1.54 / 1.28 = 1.2
                if not (0.3 <= ratio <= 1.7):
                    continue
                if min(p['h'], q['h']) / float(max(p['h'], q['h'])) < 0.6:
                    continue
                cx = 0.5 * (p['cx'] + q['cx'])
                score = abs(cx - w / 2.0)
                if best is None or score < best[0]:
                    best = (score, p, q)
        if best is None:
            return None, mask
        _, p, q = best
        x1, x2 = min(p['x'], q['x']), max(p['x'] + p['w'], q['x'] + q['w'])
        y1, y2 = min(p['y'], q['y']), max(p['y'] + p['h'], q['y'] + q['h'])
        return {'x': x1, 'y': y1, 'w': x2 - x1, 'h': y2 - y1, 'posts': (p, q)}, mask

    def _green_around(self, hsv, box):
        """Porsi piksel hijau (matras target) di pita kiri dan kanan bucket, setinggi dasar bucket.
        Matras jauh lebih lebar dari bucket, jadi di kedua sisi bucket selalu ada hijau."""
        hh, ww = hsv.shape[:2]
        pad = int(max(8, 1.0 * box['w']))
        y1 = max(0, int(box['y'] + 0.5 * box['h']))
        y2 = min(hh, int(box['y'] + 1.3 * box['h']) + 2)
        vals = []
        for xa, xb in ((box['x'] - pad, box['x']), (box['x'] + box['w'], box['x'] + box['w'] + pad)):
            xa, xb = max(0, xa), min(ww, xb)
            if xb > xa and y2 > y1:
                vals.append((cv2.inRange(hsv[y1:y2, xa:xb], self.GATE_G_LO, self.GATE_G_HI) > 0).mean())
        return float(max(vals)) if vals else 0.0

    def detect_bucket_blue(self, hsv):
        mask = self._raw_bucket_blue(hsv)
        merged = self._merge(mask)
        best = None
        for c in self._components(merged):
            if c['area'] < self.bucket_min_area or self._too_big(mask, c['w'], c['h']):
                continue
            ratio = c['w'] / float(max(c['h'], 1))
            if ratio < self.bucket_min_ratio or ratio > self.bucket_max_ratio or c['fill'] < 0.45:
                continue
            if self.bucket_need_green and self._green_around(hsv, c) < self.bucket_green_min:
                continue
            if best is None or c['area'] > best['area']:
                best = c
        return best, mask

    def _has_black_body(self, hsv, box):
        """True jika di kolom kotak ini ada piksel HITAM (V rendah) di banyak baris: tiang gate
        (bagian hitam di sela garis merah/hijau). Flare polos tidak punya bagian hitam."""
        x1, x2 = max(0, box['x'] - 1), min(hsv.shape[1], box['x'] + box['w'] + 2)
        sub = hsv[box['y']:box['y'] + box['h'], x1:x2, 2] < 70
        return bool(sub.size) and float(sub.any(axis=1).mean()) >= 0.15

    def _flare(self, mask, hsv=None, reject_black=False):
        """Flare = garis vertikal tipis. Dicoba beberapa skala lebar supaya garis yang menempel ke blob
        lebar berwarna sama (drum merah, pita jalur biru) tetap terpisah."""
        cands = []
        for sc in self.thin_scales:
            wide = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((1, sc + 1), np.uint8))
            wide = cv2.dilate(wide, np.ones((1, 3), np.uint8))
            thin = self._vclean(cv2.bitwise_and(mask, cv2.bitwise_not(wide)), close_h=self.flare_close_h, bridge_h=25)
            cands += self._vertical_boxes(thin, self.flare_min_h, self.flare_min_aspect, min_fill=0.5)
        if reject_black and hsv is not None:
            cands = [c for c in cands if not self._has_black_body(hsv, c)]
        return max(cands, key=lambda b: b['area']) if cands else None

    def detect_red_flare(self, hsv, mask_gate_red=None, mask_obs=None, gate_red_box=None, obs_box=None):
        mask = self._raw_red_flare(hsv)
        mask = self._exclude_box(mask, gate_red_box)        # tiang merah gate bukan flare (flare di balik gate tetap terlihat)
        mask = self._exclude_box(mask, obs_box)
        return self._flare(mask, hsv, reject_black=True), mask

    def detect_yellow_flare(self, hsv, mask_obs=None, obs_box=None):
        mask = self._raw_yellow_flare(hsv)
        mask = self._exclude_box(mask, obs_box)
        return self._flare(mask), mask

    def detect_blue_flare(self, hsv, mask_bkt=None, bucket_box=None):
        # bucket dan flare biru berwarna sama di world ini -> yang dikecualikan hanya KOTAK bucket
        # yang terdeteksi, bukan seluruh mask biru (itu akan menghapus flare tebal di jarak dekat).
        mask = self._raw_blue_flare(hsv)
        mask = self._exclude_box(mask, bucket_box)
        return self._flare(mask), mask

    # ------------------------------------------------------------------
    #  anotasi
    # ------------------------------------------------------------------
    def _annotate_flare(self, frame, box, frame_cx, frame_cy, color, label):
        fx, fy, fw, fh = box['x'], box['y'], box['w'], box['h']
        cx = int(fx + fw / 2.0)
        cy = int(fy + fh / 2.0)
        dx = cx - int(frame_cx)
        area_r = (fw * fh) / (frame.shape[1] * frame.shape[0])
        cv2.rectangle(frame, (fx, fy), (fx + fw, fy + fh), color, 2)
        cv2.circle(frame, (cx, cy), 5, (0, 0, 255), -1)
        cv2.line(frame, (int(frame_cx), int(frame_cy)), (cx, cy), (255, 255, 255), 1)
        cv2.putText(frame,
                    f"{label} dx={dx:+.0f} area={area_r:.4f}",
                    (fx, max(fy - 6, 12)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.45, color, 1)

    def _on_mouse(self, event, x, y, flags, param):
        if event == cv2.EVENT_LBUTTONDOWN and self.last_hsv is not None:
            h, w = self.last_hsv.shape[:2]
            if 0 <= x < w and 0 <= y < h:
                hh, ss, vv = (int(v) for v in self.last_hsv[y, x])
                self.get_logger().info(f"HSV @ ({x},{y}) = ({hh}, {ss}, {vv})")

    # ------------------------------------------------------------------
    #  callback utama
    # ------------------------------------------------------------------
    def image_callback(self, msg):
        frame = self.bridge.imgmsg_to_cv2(msg, 'bgr8')
        h, w, _ = frame.shape

        frame_cx = w / 2.0
        frame_cy = h / 2.0

        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        self.last_hsv = hsv
        cv2.circle(frame, (int(frame_cx), int(frame_cy)), 6, (0, 255, 255), -1)

        # ─────────────────────────────────────────────────
        # 1. GATE FINAL
        # ─────────────────────────────────────────────────
        gate_result, _, mask_gate_red, mask_gate_green = self.detect_gate_final(hsv)
        msg_gate = self._build_gate_msg(gate_result, w, h)
        gate_box = None

        if gate_result is not None:
            gate_box = self._gate_bbox(gate_result)
            for key, col in (('red_post', (0, 0, 200)), ('green_post', (0, 200, 0))):
                b = gate_result[key]
                cv2.rectangle(frame, (b['x'], b['y']), (b['x'] + b['w'], b['y'] + b['h']), col, 1)
            gx_min, gy_min, gx_max, gy_max = gate_box
            cv2.rectangle(frame, (gx_min, gy_min), (gx_max, gy_max), (0, 255, 0), 3)
            if gate_result['bar_row'] is not None:
                cv2.line(frame, (gx_min, gate_result['bar_row']), (gx_max, gate_result['bar_row']), (255, 0, 255), 2)
            cv2.circle(frame, (int(msg_gate.center_x), int(msg_gate.center_y)), 6, (0, 0, 255), -1)
            cv2.line(frame,
                     (int(frame_cx), int(frame_cy)),
                     (int(msg_gate.center_x), int(msg_gate.center_y)),
                     (255, 255, 255), 2)
            cv2.putText(frame,
                        f"[GATE] cx_norm={msg_gate.center_x_norm:+.2f} dist={msg_gate.distance:.3f}",
                        (10, 105), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 0), 2)
            self.get_logger().info(
                f"[GATE] cx_norm={msg_gate.center_x_norm:.3f} dist={msg_gate.distance:.3f}",
                throttle_duration_sec=1.0)
        else:
            cv2.putText(frame, "Gate NOT detected", (10, 105), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 1)

        # ─────────────────────────────────────────────────
        # 2. OBSTACLE (flare oranye)
        # ─────────────────────────────────────────────────
        orange_box, mask_obs = self.detect_obstacle(hsv)
        msg_obstacle = self._empty_msg("orange_flare")

        if orange_box is not None:
            msg_obstacle, _, _ = self._fill_msg(msg_obstacle, orange_box, w, h)
            self._annotate_flare(frame, orange_box, frame_cx, frame_cy, (0, 165, 255), "[OBS]")
            self.get_logger().info(
                f"[OBSTACLE] cx_norm={msg_obstacle.center_x_norm:+.2f} dist={msg_obstacle.distance:.3f}",
                throttle_duration_sec=1.0)
        else:
            cv2.putText(frame, "Obstacle NOT detected", (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 165, 255), 1)

        # ─────────────────────────────────────────────────
        # 3. BUCKET BLUE
        # ─────────────────────────────────────────────────
        bucket_box, mask_bkt = self.detect_bucket_blue(hsv)
        msg_bucket = self._empty_msg("bucket_blue")

        if bucket_box is not None:
            msg_bucket, _, _ = self._fill_msg(msg_bucket, bucket_box, w, h)
            bx, by, bw, bh = bucket_box['x'], bucket_box['y'], bucket_box['w'], bucket_box['h']
            bcx = int(bx + bw / 2.0)
            bcy = int(by + bh / 2.0)
            cv2.rectangle(frame, (bx, by), (bx + bw, by + bh), (255, 180, 0), 3)
            cv2.circle(frame, (bcx, bcy), 6, (0, 255, 255), -1)
            cv2.line(frame, (int(frame_cx), int(frame_cy)), (bcx, bcy), (255, 255, 255), 1)
            cv2.putText(frame,
                        f"[BUCKET] cx_norm={msg_bucket.center_x_norm:+.2f} "
                        f"area={msg_bucket.bbox_area_ratio:.4f}",
                        (bx, max(by - 6, 12)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 180, 0), 2)
            self.get_logger().info(
                f"[BUCKET_BLUE] cx_norm={msg_bucket.center_x_norm:+.2f} "
                f"area={msg_bucket.bbox_area_ratio:.4f}", throttle_duration_sec=1.0)
        else:
            cv2.putText(frame, "Bucket Blue NOT detected", (10, 125), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 180, 0), 1)

        # ─────────────────────────────────────────────────
        # 4. RED FLARE
        # ─────────────────────────────────────────────────
        red_box, _ = self.detect_red_flare(hsv, mask_gate_red=mask_gate_red, mask_obs=mask_obs,
                                           gate_red_box=gate_result['red_post'] if gate_result is not None else None,
                                           obs_box=orange_box)
        msg_red = self._empty_msg("red_flare")

        if red_box is not None:
            msg_red, _, _ = self._fill_msg(msg_red, red_box, w, h)
            self._annotate_flare(frame, red_box, frame_cx, frame_cy, (0, 0, 220), "[RED]")
            self.get_logger().info(
                f"[RED] cx_norm={msg_red.center_x_norm:+.2f} dist={msg_red.distance:.3f}",
                throttle_duration_sec=1.0)
        else:
            cv2.putText(frame, "Red Flare NOT detected", (10, 45), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 220), 1)

        # ─────────────────────────────────────────────────
        # 5. YELLOW FLARE
        # ─────────────────────────────────────────────────
        yellow_box, _ = self.detect_yellow_flare(hsv, mask_obs=mask_obs, obs_box=orange_box)
        msg_yellow = self._empty_msg("yellow_flare")

        if yellow_box is not None:
            msg_yellow, _, _ = self._fill_msg(msg_yellow, yellow_box, w, h)
            self._annotate_flare(frame, yellow_box, frame_cx, frame_cy, (0, 220, 220), "[YEL]")
            self.get_logger().info(
                f"[YELLOW] cx_norm={msg_yellow.center_x_norm:+.2f} dist={msg_yellow.distance:.3f}",
                throttle_duration_sec=1.0)
        else:
            cv2.putText(frame, "Yellow Flare NOT detected", (10, 65), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 220, 220), 1)

        # ─────────────────────────────────────────────────
        # 6. BLUE FLARE
        # ─────────────────────────────────────────────────
        blue_box, _ = self.detect_blue_flare(hsv, mask_bkt=mask_bkt, bucket_box=bucket_box)
        msg_blue = self._empty_msg("blue_flare")

        if blue_box is not None:
            msg_blue, _, _ = self._fill_msg(msg_blue, blue_box, w, h)
            self._annotate_flare(frame, blue_box, frame_cx, frame_cy, (220, 100, 0), "[BLU]")
            self.get_logger().info(
                f"[BLUE] cx_norm={msg_blue.center_x_norm:+.2f} dist={msg_blue.distance:.3f}",
                throttle_duration_sec=1.0)
        else:
            cv2.putText(frame, "Blue NOT detected", (10, 85), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (220, 100, 0), 1)

        # ─────────────────────────────────────────────────
        # 7. GATE KUALIFIKASI (tiang oranye tipis)
        # ─────────────────────────────────────────────────
        qual_box, _ = self.detect_qualification_gate(hsv)
        msg_qual = self._empty_msg("qualification_gate")

        if qual_box is not None:
            msg_qual, _, _ = self._fill_msg(msg_qual, qual_box, w, h)
            self._annotate_flare(frame, qual_box, frame_cx, frame_cy, (0, 200, 255), "[QUAL]")
            self.get_logger().info(
                f"[QUAL_GATE] cx_norm={msg_qual.center_x_norm:+.2f} dist={msg_qual.distance:.3f}",
                throttle_duration_sec=1.0)
        else:
            cv2.putText(frame, "Qual Gate NOT detected", (10, 145), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 200, 255), 1)

        self.pub_obstacle.publish(msg_obstacle)
        self.pub_gate.publish(msg_gate)
        self.pub_red_flare.publish(msg_red)
        self.pub_yellow_flare.publish(msg_yellow)
        self.pub_blue_flare.publish(msg_blue)
        self.pub_bucket_blue.publish(msg_bucket)
        self.pub_qual_gate.publish(msg_qual)

        if self.show_window:
            try:
                cv2.imshow(WINDOW_NAME, frame)
                if not self._mouse_ready:
                    cv2.setMouseCallback(WINDOW_NAME, self._on_mouse)
                    self._mouse_ready = True
                cv2.waitKey(1)
            except cv2.error:
                self.show_window = False
                self.get_logger().warn('OpenCV tidak bisa membuka window (headless?); '
                                       'gunakan -p show_window:=false')

def main(args=None):
    rclpy.init(args=args)
    node = CameraSimSauvc()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        cv2.destroyAllWindows()
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()