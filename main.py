import mediapipe as mp
import streamlit as st
import os
import time
import pandas as pd
from services.auth.login_wall import render_login_wall
from services.state.session_defaults import initial_session_defaults
from services.config.workout_config import EXERCISE_OPTIONS
from services.ui.style_loader import load_css, inject_local_font, inject_webrtc_styles
from services.persistence.exercise_repository import init_db
from streamlit_webrtc import webrtc_streamer, WebRtcMode
from services.vision.exercise_video_processor import VideoProcessorClass
from services.tracking.metrics import sync_metrics_update
from services.persistence.exercise_repository import get_users_exercises
from groq import Groq
from services.coaching.llm import LLMCoach
from services.coaching.tts import TextToSpeech
from services.coaching.voice_pipeline import VoicePipeline
from dotenv import load_dotenv
from pathlib import Path


class LiveProcessor(VideoProcessorClass):
    last_frame = None

    def recv(self, frame):
        result = super().recv(frame)
        self.last_frame = time.monotonic()
        return result

    async def recv_queued(self, frames):
        handler = getattr(super(), "recv_queued", None)
        result = await handler(frames) if handler else [self.recv(frames[-1])]
        if result:
            self.last_frame = time.monotonic()
        return result


def clear_coach():
    state = st.session_state
    old = state.get("voice_pipeline")
    if old is not None:
        old.close()
    state.update(voice_pipeline=None, coach_feedback=None, audio_to_play=None,
                 coach_error=None, camera_live=False)


def start_coach():
    state = st.session_state
    state.camera_live = True
    if not state.get("timer_started"):
        state.set_cycle_started_at = time.time()
        state.timer_started = True
    if state.last_notified_workout_complete:
        return
    key = os.getenv("GROQ_API_KEY", "").strip()
    if not key:
        state.coach_error = "GROQ_API_KEY missing in .env. Rep counting is still active."
        return
    try:
        client = Groq(api_key=key, timeout=12.0, max_retries=0)
        state.voice_pipeline = VoicePipeline(LLMCoach(client), TextToSpeech())
        state.voice_pipeline.process_event("workout_started", state.exercise_type, {})
    except Exception as exc:
        state.coach_error = "Coach initialization failed: " + type(exc).__name__


@st.fragment(run_every=0.5)
def show_progress():
    st.divider()

    exercise = st.session_state.get("exercise_type")
    total_reps = st.session_state.get("reps")
    current_set_reps = st.session_state.get("current_set_reps")
    reps_per_set = st.session_state.get("reps_per_set")
    sets_completed = st.session_state.get("sets_completed")
    target_sets = st.session_state.get("target_sets")

    st.subheader("Progress")

    st.metric("Total Reps", f"{total_reps}")
    st.metric("Current Set Reps", f"{current_set_reps} / {reps_per_set}")
    st.metric("Sets Completed", f"{sets_completed} / {target_sets}")

    st.divider()

    if exercise == "Squats":
        st.subheader("Squat Metrics")
        st.metric("Knee Angle", f"{st.session_state.knee_angle}°")
        st.metric("Back Angle", f"{st.session_state.back_angle}°")
        st.metric("Depth Status", st.session_state.depth_status)

    elif exercise == "Push-ups":
        st.subheader("Push-up Metrics")
        st.metric("Elbow Angle", f"{st.session_state.elbow_angle}°")
        st.metric("Body Alignment", st.session_state.body_alignment)
        st.metric("Hip Position", st.session_state.hip_status)

    elif exercise == "Biceps Curls (Dumbbell)":
        st.subheader("Curl Metrics")
        st.metric("Elbow Angle", f"{st.session_state.elbow_angle}°")
        st.metric("Shoulder Stability", st.session_state.shoulder_status)
        st.metric("Swing Detection", st.session_state.swing_status)

    elif exercise == "Shoulder Press":
        st.subheader("Shoulder Press Metrics")
        st.metric("Elbow Angle", f"{st.session_state.elbow_angle}°")
        st.metric("Arm Extension", st.session_state.extension_status)
        st.metric("Back Arch", st.session_state.back_arch_status)

    elif exercise == "Lunges":
        st.subheader("Lunge Metrics")
        st.metric("Front Knee Angle", f"{st.session_state.front_knee_angle}°")
        st.metric("Torso Angle", f"{st.session_state.torso_angle}°")
        st.metric("Balance Status", st.session_state.balance_status)

@st.fragment(run_every=0.4)
def live_feedback(context):
    state = st.session_state
    if not state.workout_started:
        return
    processor = context.video_processor if context.state.playing else None
    stamp = getattr(processor, "last_frame", None)
    if stamp is None or time.monotonic() - stamp > 5:
        if state.get("camera_live"):
            clear_coach()
        st.caption("Waiting for live camera frames. The coach starts automatically.")
        return
    if not state.get("camera_live"):
        start_coach()
    sync_metrics_update(context)
    coach = state.get("voice_pipeline")
    if coach is not None:
        coach.tick(state)
    if state.get("coach_feedback"):
        st.success(f"Coach: {state.coach_feedback}")
    elif coach and coach.busy:
        st.caption("Preparing coaching feedback…")
    if state.get("audio_to_play"):
        st.audio(state.audio_to_play, format="audio/mpeg", autoplay=True)
    if state.get("coach_error"):
        st.warning(state.coach_error)


def main():
    st.set_page_config(
        page_icon="🏋️‍♀️",
        page_title="AI Real-time GYM Coach",
        initial_sidebar_state="expanded",
        layout="centered"
    )

    load_css(os.path.join(os.getcwd(), "static", "style.css"))
    inject_local_font(os.path.join(os.getcwd(), "static", "AdobeClean.otf"), "AdobeClean")

    init_db()

    if not render_login_wall():
        return 

    initial_session_defaults()

    # Load environment variables
    env_path = Path(__file__).resolve().parent / ".env"
    load_dotenv(dotenv_path=env_path, override=True)

    workout_started = st.session_state.workout_started
    with st.sidebar:
        st.title("🏋️‍♂️ Apna AI Coach")
        if st.session_state.username:
            st.caption(
                f"👤 Login as {st.session_state.username}"
            )

        st.divider()

        st.subheader("Workout Plan")

        if not workout_started:
            plan_exercise = st.radio("Exercise", options=EXERCISE_OPTIONS, key="plan_exercise")
            plan_sets = st.number_input("Sets", min_value=1, max_value=50, key="plan_sets", step=1)

            plan_reps = st.number_input("Reps per Set", min_value=1, max_value=50, key="plan_reps", step=1)

            st.markdown("")

            start_session_button = st.button("Start Workout", width="stretch", key="start_session_button")

            if start_session_button:
                st.session_state.exercise_type = plan_exercise
                st.session_state.target_sets = int(plan_sets)
                st.session_state.reps_per_set = int(plan_reps)
                clear_coach()
                state = st.session_state
                state.update(workout_started=True, reps=0, sets_completed=0,
                             current_set_reps=0, workout_completed=False,
                             workout_complete=False, timer_started=False,
                             last_saved_sets_completed=0, last_notified_sets_completed=0,
                             last_notified_workout_complete=False)
                state.camera_id = state.get("camera_id", 0) + 1
                st.rerun()
        else:
            exercise = st.session_state.get("exercise_type")
            sets = st.session_state.get("target_sets")
            reps = st.session_state.get("reps_per_set")

            st.info(f"**{exercise}** -- {sets} Sets / {reps} Reps")

            end_session_button = st.button("End Workout", key="end_session_button", width="stretch")

            if end_session_button:
                clear_coach()
                st.session_state.workout_started = False
                st.rerun()

            show_progress()

    st.title("AI Real-time GYM Coach")
    st.markdown("#### Real-time pose detection with proactive AI voice coaching")

    if not workout_started:
        st.markdown(
            """
            <div style="
                border: 10px dashed #444;
                border-radius: 0px;
                padding: 48px 32px;
                text-align: center;
                color: #888;
                margin-top: 32px;
                margin-bottom: 32px;
            ">
                <h2 style="color:#ccc; margin-bottom:8px;">👈 Set your workout plan</h2>
                <p style="font-size:1.05rem;">
                    Choose your exercise, sets and reps in the sidebar,<br>
                    then click <strong>Start Workout</strong>, then press START on the camera. Coaching starts automatically.
                </p>
            </div>
            """,
            unsafe_allow_html=True,
        )
    else:
        # No external ICE lookup for a same-machine browser and Python server.
        local = st.context.headers.get("Host", "").split(":")[0] in ("localhost", "127.0.0.1")
        servers = [] if local else [{"urls": ["stun:stun.l.google.com:19302"]}]
        exercise = st.session_state.exercise_type

        def make_processor():
            processor = LiveProcessor()
            processor.set_exercise(exercise)
            return processor

        context = webrtc_streamer(
            key=f"exercise-analysis-{st.session_state.get('camera_id', 0)}",
            mode=WebRtcMode.SENDRECV,
            video_processor_factory=make_processor,
            rtc_configuration={"iceServers": servers},
            media_stream_constraints={"video": True, "audio": False},
            async_processing=True,
        )
        inject_webrtc_styles()
        live_feedback(context)

    st.divider()

    st.markdown("#### Workout History")

    user_id = st.session_state.get("user_id", 0)

    if isinstance(user_id, int):
        history_rows = get_users_exercises(user_id)

        arr = [
            {
                "Exercise": row['exercise_name'],
                "Reps": row['reps'],
                "Sets": row['sets'],
                "Time (sec)": row['time'],
                "Date": row['created_at']
            }
            for row in history_rows
        ]

        df = pd.DataFrame(arr)

        if not df.empty:
            df["Date"] = pd.to_datetime(df["Date"]).dt.date
            agg_df = df.groupby(["Exercise", "Date"]).agg({
                "Reps": 'sum',
                "Sets": "sum",
                "Time (sec)": "sum"
            }).reset_index()
            agg_df.index += 1
            st.table(agg_df, border="horizontal")
        else:
            st.info("No workout history found.")


if __name__ == "__main__":
    main()
    