"""Run this script once to find OpenCV camera indices before starting the pipeline.

Usage:
    python discover_cameras.py
"""
import cv2


def main():
    print('Scanning camera indices 0–9 ...\n')
    for i in range(10):
        cap = cv2.VideoCapture(i, cv2.CAP_DSHOW)
        if cap.isOpened():
            w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
            h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            # Read one frame to confirm the feed is live
            ret, _ = cap.read()
            status = 'live' if ret else 'no frame'
            print(f'  Camera {i}: {w}x{h}  [{status}]')
            cap.release()
        else:
            print(f'  Camera {i}: not available')

    print('\nSet camera_index and broadcast_index in config.py accordingly.')
    print('Expected layout:')
    print('  camera_index    = physical webcam')
    print('  broadcast_index = "Camera (NVIDIA Broadcast)" virtual cam')


if __name__ == '__main__':
    main()
