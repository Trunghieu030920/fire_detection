"""
FireDetector - ONNX Runtime GPU inference cho YOLOv8 fire/smoke detection.
Tối ưu cho FPS cao với GPU acceleration.
"""

import cv2
import numpy as np
import os
import sys

# Fix UnicodeEncodeError trên Windows console (cp1252 không hỗ trợ emoji)
if sys.stdout.encoding and sys.stdout.encoding.lower() != 'utf-8':
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    except AttributeError:
        pass  # Python < 3.7


# ── Load DLLs dynamically if using CUDA on Windows ──
if sys.platform == "win32":
    from pathlib import Path
    backend_dir = Path(__file__).resolve().parent.parent.parent
    discovered_dirs = [
        str(backend_dir),
        str(Path.cwd()),
    ]

    # 1. Quét từ biến môi trường hệ thống (NVIDIA installer tự động tạo)
    for env_name in ('CUDA_PATH', 'CUDA_HOME'):
        env_val = os.environ.get(env_name)
        if env_val and os.path.exists(env_val):
            candidate = os.path.join(env_val, 'bin')
            if os.path.isdir(candidate):
                discovered_dirs.append(candidate)

    # 2. Quét động thư mục cài đặt mặc định của NVIDIA Toolkit (hỗ trợ bất kỳ phiên bản nào trên máy hội đồng)
    nv_base = r'C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA'
    if os.path.isdir(nv_base):
        try:
            for sub in os.listdir(nv_base):
                candidate = os.path.join(nv_base, sub, 'bin')
                if os.path.isdir(candidate):
                    discovered_dirs.append(candidate)
        except Exception:
            pass

    # 3. Quét các gói CUDA/cuDNN cài qua pip (nếu có)
    try:
        import site
        for sp in site.getsitepackages():
            nv_path = os.path.join(sp, 'nvidia')
            if os.path.isdir(nv_path):
                for pkg in os.listdir(nv_path):
                    candidate = os.path.join(nv_path, pkg, 'bin')
                    if os.path.isdir(candidate):
                        discovered_dirs.append(candidate)
    except Exception:
        pass

    # 4. Quét thư mục CUDA DLLs từ PyTorch (nếu có)
    try:
        import torch
        torch_lib = os.path.join(os.path.dirname(torch.__file__), 'lib')
        if os.path.isdir(torch_lib):
            discovered_dirs.append(torch_lib)
    except Exception:
        pass

    # Đăng ký toàn bộ thư mục DLL đã phát hiện vào hệ thống
    for d in set(discovered_dirs):
        if d and os.path.isdir(d):
            if hasattr(os, 'add_dll_directory'):
                try:
                    os.add_dll_directory(d)
                except Exception:
                    pass
            os.environ['PATH'] = d + os.pathsep + os.environ['PATH']

import onnxruntime as ort

class FireDetector:
    """YOLOv8 fire/smoke detector sử dụng ONNX Runtime với GPU."""

    CLASS_NAMES = {0: 'Fire', 1: 'Other', 2: 'Smoke'}
    COLORS = {
        'Fire':  (0, 69, 255),    # Cam đỏ (BGR)
        'Smoke': (0, 255, 255),   # Vàng (BGR)
        'Other': (255, 200, 0),   # Xanh dương nhạt (BGR)
    }

    def __init__(self, model_path, conf_fire=0.4, conf_smoke=0.4, iou_threshold=0.45):
        self.conf_fire = conf_fire
        self.conf_smoke = conf_smoke
        self.iou_threshold = iou_threshold

        # ── Khởi tạo ONNX Session với GPU ưu tiên, fallback CPU ──
        sess_options = ort.SessionOptions()
        sess_options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        sess_options.intra_op_num_threads = 4
        sess_options.log_severity_level = 3  # Giảm log noise

        self.session = None
        self.using_gpu = False
        self.gpu_provider = 'CPU'

        available = ort.get_available_providers()

        # Thứ tự ưu tiên: CUDA → DirectML → CPU
        cuda_options = {
            'device_id': 0,
            'arena_extend_strategy': 'kNextPowerOfTwo',
            'cudnn_conv_algo_search': 'DEFAULT',
            'do_copy_in_default_stream': True,
        }

        PROVIDER_CHAIN = [
            (('CUDAExecutionProvider', cuda_options), 'CUDA'),
            ('CUDAExecutionProvider', 'CUDA'),
            ('DmlExecutionProvider',  'DirectML'),
        ]

        for ep_spec, ep_label in PROVIDER_CHAIN:
            ep_name = ep_spec[0] if isinstance(ep_spec, tuple) else ep_spec
            if ep_name not in available:
                continue
            try:
                sess = ort.InferenceSession(
                    model_path, sess_options,
                    providers=[ep_spec, 'CPUExecutionProvider']
                )
                actual_providers = sess.get_providers()
                if ep_name not in actual_providers:
                    continue
                # Test inference thực tế
                input_meta = sess.get_inputs()[0]
                img_sz = input_meta.shape[2] if isinstance(input_meta.shape[2], int) else 640
                dummy = np.random.randn(1, 3, img_sz, img_sz).astype(np.float32)
                sess.run(None, {input_meta.name: dummy})
                
                self.session = sess
                self.using_gpu = True
                self.gpu_provider = ep_label
                print(f"[INFO] ONNX Runtime: {ep_label} GPU dang hoat dong")
                break
            except Exception as e:
                print(f"[WARN] {ep_label} khong kha dung ({type(e).__name__}), chuyen sang provider tiep theo...")
                continue

        # Fallback CPU nếu không có GPU khả dụng
        if self.session is None:
            self.session = ort.InferenceSession(
                model_path, sess_options,
                providers=['CPUExecutionProvider']
            )
            print("[INFO] ONNX Runtime: Su dung CPU")

        # ── Đọc metadata model ──
        input_meta = self.session.get_inputs()[0]
        self.input_name = input_meta.name
        self.input_shape = input_meta.shape  # [1, 3, 640, 640]
        self.img_size = self.input_shape[2] if isinstance(self.input_shape[2], int) else 640

        output_meta = self.session.get_outputs()[0]
        self.output_name = output_meta.name

        # Auto-detect classes từ model metadata
        model_meta = self.session.get_modelmeta()
        if 'names' in model_meta.custom_metadata_map:
            try:
                import ast
                names = ast.literal_eval(model_meta.custom_metadata_map['names'])
                self.CLASS_NAMES = {k: v.capitalize() for k, v in names.items()}
                print(f"[INFO] Model classes: {self.CLASS_NAMES}")
            except Exception:
                pass

        # Lưu ID các class thường dùng để tra cứu O(1)
        self.fire_class_id = next((k for k, v in self.CLASS_NAMES.items() if v.lower() == 'fire'), 1)
        self.smoke_class_id = next((k for k, v in self.CLASS_NAMES.items() if v.lower() == 'smoke'), 0)

        print(f"[INFO] Model loaded: input={self.input_shape}, output={output_meta.shape}")
        print(f"[INFO] Provider: {self.gpu_provider} {'(GPU)' if self.using_gpu else ''}".strip())

        # ── Warmup inference ──
        self._warmup()

    def _warmup(self):
        """Chạy warmup inference để ổn định performance."""
        try:
            dummy = np.random.randn(1, 3, self.img_size, self.img_size).astype(np.float32)
            for _ in range(3):
                self.session.run(None, {self.input_name: dummy})
            print("[INFO] Model warmup hoan tat")
        except Exception as e:
            print(f"[WARN] Model warmup loi (khong anh huong): {e}")


    def preprocess(self, img):
        """Letterbox resize + normalize → NCHW float32 tensor."""
        h, w = img.shape[:2]
        scale = min(self.img_size / h, self.img_size / w)
        nh, nw = int(h * scale), int(w * scale)

        # Tối ưu chuẩn: resize trên ảnh BGR trước, sau đó chỉ chuyển RGB trên ảnh 640x nhỏ (tiết kiệm 75% CPU)
        resized = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_LINEAR)
        resized_rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)

        padded = np.full((self.img_size, self.img_size, 3), 114, dtype=np.uint8)
        pad_h = (self.img_size - nh) // 2
        pad_w = (self.img_size - nw) // 2
        padded[pad_h:pad_h + nh, pad_w:pad_w + nw] = resized_rgb

        blob = padded.astype(np.float32) / 255.0
        blob = blob.transpose(2, 0, 1)[np.newaxis, ...]

        return blob, scale, pad_w, pad_h

    def postprocess(self, output, scale, pad_w, pad_h, orig_h, orig_w):
        """Parse YOLO output cực nhanh bằng OpenCV C++ NMSBoxes (< 0.2ms), lọc ngưỡng và NMS độc lập theo từng class."""
        predictions = output[0]  # [num_classes + 4, 8400] hoặc [8400, num_classes + 4]

        if predictions.shape[0] < predictions.shape[1]:
            predictions = predictions.T  # [8400, 4 + num_classes]

        scores = predictions[:, 4:]
        num_classes = scores.shape[1]

        # Ngưỡng lọc riêng từng class (tránh argmax loại oan class có ngưỡng thấp hơn)
        thresh_vec = np.full(num_classes, self.conf_fire, dtype=np.float32)
        if 0 <= self.smoke_class_id < num_classes:
            thresh_vec[self.smoke_class_id] = self.conf_smoke
        if 0 <= self.fire_class_id < num_classes:
            thresh_vec[self.fire_class_id] = self.conf_fire

        # Lọc ngưỡng riêng từng class trước khi chọn class (tránh class ngưỡng cao hơn đè mất class ngưỡng thấp)
        masked_scores = np.where(scores >= thresh_vec, scores, -1.0)
        best_classes = np.argmax(masked_scores, axis=1)
        best_confs = masked_scores[np.arange(len(masked_scores)), best_classes]

        valid_idx = np.where(best_confs >= 0.0)[0]
        if len(valid_idx) == 0:
            return []

        boxes = predictions[valid_idx, :4]
        confs = best_confs[valid_idx]
        cand_classes = best_classes[valid_idx]

        # Chuyển đổi tọa độ box về ảnh gốc
        cx, cy, bw, bh = boxes[:, 0], boxes[:, 1], boxes[:, 2], boxes[:, 3]
        x1 = np.clip((cx - bw / 2.0 - pad_w) / scale, 0, orig_w)
        y1 = np.clip((cy - bh / 2.0 - pad_h) / scale, 0, orig_h)
        x2 = np.clip((cx + bw / 2.0 - pad_w) / scale, 0, orig_w)
        y2 = np.clip((cy + bh / 2.0 - pad_h) / scale, 0, orig_h)
        w = np.maximum(0.0, x2 - x1)
        h = np.maximum(0.0, y2 - y1)

        # Chạy NMS độc lập theo từng class bằng C++ SIMD NMSBoxes (không triệt tiêu chéo giữa Lửa và Khói)
        results = []
        for cid in np.unique(cand_classes):
            cid_int = int(cid)
            cls_mask = np.where(cand_classes == cid)[0]
            cls_boxes = np.stack([x1[cls_mask], y1[cls_mask], w[cls_mask], h[cls_mask]], axis=1).tolist()
            cls_confs = confs[cls_mask].tolist()

            nms_indices = cv2.dnn.NMSBoxes(cls_boxes, cls_confs, float(thresh_vec[cid_int]), self.iou_threshold)
            if len(nms_indices) == 0:
                continue

            cls_name = self.CLASS_NAMES.get(cid_int, 'Unknown')
            for idx in np.array(nms_indices).flatten():
                orig_idx = cls_mask[idx]
                results.append({
                    'class_id': cid_int,
                    'class_name': cls_name,
                    'confidence': float(confs[orig_idx]),
                    'bbox': [int(x1[orig_idx]), int(y1[orig_idx]), int(x2[orig_idx]), int(y2[orig_idx])]
                })

        results.sort(key=lambda d: d['confidence'], reverse=True)
        return results

    def detect(self, frame):
        """Chạy detection trên 1 frame, trả về list detections."""
        orig_h, orig_w = frame.shape[:2]
        blob, scale, pad_w, pad_h = self.preprocess(frame)

        outputs = self.session.run(None, {self.input_name: blob})
        detections = self.postprocess(outputs[0], scale, pad_w, pad_h, orig_h, orig_w)

        return detections

    def draw_detections(self, frame, detections):
        """Vẽ bounding boxes + labels sắc nét, tự chuẩn hóa khung hình độ phân giải thấp."""
        if not detections:
            return frame
        h, w = frame.shape[:2]
        short_side = min(h, w)

        # Nếu khung hình gốc quá nhỏ (< 600px), nâng nhẹ lên mốc hiển thị 600px để chữ & viền nét mịn, không vỡ hạt hay che đối tượng
        if short_side < 600:
            up_scale = 600.0 / short_side
            annotated = cv2.resize(
                frame,
                (int(round(w * up_scale)), int(round(h * up_scale))),
                interpolation=cv2.INTER_LINEAR,
            )
            box_thick = 2
            font_scale = 0.50
            text_thick = 1
            pad_x, pad_y = 6, 4
        else:
            up_scale = 1.0
            annotated = frame.copy()
            if short_side >= 950:
                box_thick, font_scale, text_thick, pad_x, pad_y = 2, 0.65, 2, 7, 5
            else:
                box_thick, font_scale, text_thick, pad_x, pad_y = 2, 0.55, 1, 6, 4

        ah, aw = annotated.shape[:2]
        font = cv2.FONT_HERSHEY_SIMPLEX

        for det in detections:
            bx1, by1, bx2, by2 = det['bbox']
            if up_scale != 1.0:
                x1 = int(round(bx1 * up_scale))
                y1 = int(round(by1 * up_scale))
                x2 = int(round(bx2 * up_scale))
                y2 = int(round(by2 * up_scale))
            else:
                x1, y1, x2, y2 = bx1, by1, bx2, by2

            cls_name = det['class_name']
            conf = det['confidence']
            color = self.COLORS.get(cls_name, (255, 255, 255))

            # Bounding box
            cv2.rectangle(annotated, (x1, y1), (x2, y2), color, box_thick, cv2.LINE_AA)

            # Label background
            label = f"{cls_name} {conf:.0%}"
            (tw, th), _ = cv2.getTextSize(label, font, font_scale, text_thick)
            lbl_w = tw + pad_x * 2
            lbl_h = th + pad_y * 2

            # Chữ tối cho nền sáng (Smoke/vàng), chữ trắng cho nền tối (Fire/đỏ)
            text_color = (20, 20, 20) if cls_name == 'Smoke' else (255, 255, 255)

            # Ưu tiên đặt nhãn phía trên box; nếu chạm mép trên thì đặt ngay dưới box (hoặc mép trên trong frame)
            lbl_x = min(max(0, x1), max(0, aw - lbl_w))
            if y1 - lbl_h >= 0:
                lbl_top = y1 - lbl_h
                lbl_bot = y1
            elif y2 + lbl_h <= ah:
                lbl_top = y2
                lbl_bot = y2 + lbl_h
            else:
                lbl_top = max(0, y1)
                lbl_bot = min(ah, lbl_top + lbl_h)

            cv2.rectangle(annotated, (lbl_x, lbl_top), (min(aw, lbl_x + lbl_w), lbl_bot), color, -1)
            cv2.putText(
                annotated, label, (lbl_x + pad_x, lbl_bot - pad_y),
                font, font_scale, text_color, text_thick, cv2.LINE_AA
            )

        return annotated
