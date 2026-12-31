"""Temporary diagnostic page for pages/Camera_Check.py. No TURN, LLM or database calls."""
from importlib.metadata import version
from threading import Lock
from time import monotonic

import streamlit as st
from streamlit_webrtc import WebRtcMode, webrtc_streamer


class Counter:
    def __init__(self):
        self.lock = Lock()
        self.count = 0
        self.last = None

    def echo(self, frame):
        with self.lock:
            self.count += 1
            self.last = monotonic()
        return frame

    def read(self):
        with self.lock:
            return self.count, self.last


def status(count, last, now):
    if not count:
        return "Waiting for the first video frame."
    if now - last > 4:
        return "Frames stopped arriving. Stop the test and retry."
    return "Live frames are reaching Python."


@st.fragment(run_every=1.0)
def report(counter):
    n, last = counter.read()
    st.metric("Frames received by Python", n)
    st.write(status(n, last, monotonic()))


def main():
    st.title("Camera check")
    if not st.session_state.get("username"):
        st.info("Sign in on the main page, then open Camera Check from the sidebar.")
        return
    if st.session_state.get("workout_started"):
        st.warning("End the workout on the main page first to release the camera.")
        return
    st.caption("Streamlit " + version("streamlit") + " · streamlit-webrtc " + version("streamlit-webrtc"))
    choice = st.radio("Choose one test", ["Off", "1 · Camera preview", "2 · Live video", "3 · Upload only"])
    if choice == "Off" or choice.startswith("1"):
        st.session_state.check_mode = None
    if choice == "Off":
        st.write("Start with the camera preview. Stop each live test before switching.")
        return
    if choice.startswith("1"):
        st.caption("Check for a moving preview. You do not need to take a picture. Select Off afterwards.")
        st.camera_input("Camera preview")
        return
    upload = choice.startswith("3")
    st.write("Press START. Live video goes to the app server. This test does not record it or send audio.")
    st.caption("Upload only checks the frame counter. No return video is expected." if upload
               else "Look for moving video and a rising frame counter.")
    key = "check_upload" if upload else "check_echo"
    if st.session_state.get("check_mode") != key:
        st.session_state.check_mode = key
        st.session_state.check_counter = Counter()
    counter = st.session_state.check_counter
    webrtc_streamer(
        key=key,
        mode=WebRtcMode.SENDONLY if upload else WebRtcMode.SENDRECV,
        video_frame_callback=counter.echo,
        rtc_configuration={"iceServers": [{"urls": ["stun:stun.l.google.com:19302"]}]},
        media_stream_constraints={"video": {"width": {"ideal": 640}, "height": {"ideal": 480},
                                           "frameRate": {"ideal": 15}}, "audio": False},
        async_processing=False,
    )
    report(counter)


main()
