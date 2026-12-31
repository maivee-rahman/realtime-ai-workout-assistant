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
import base64
import tempfile
from fractions import Fraction
from io import BytesIO
from types import SimpleNamespace
import av
from PIL import Image
import streamlit.components.v1 as components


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
    update_feedback(context)


def update_feedback(context):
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



# Keep the component in one Python file. Only the static HTML is shared.
CAMERA_HTML = r'''<!doctype html><meta charset="utf-8">
<style>
body{margin:0;font:14px system-ui;color:#8996a8}
#stage{position:relative;max-width:100%;background:#111827;border-radius:12px;overflow:hidden}
video,img{width:100%;display:block} [hidden]{display:none!important}
#pose{position:absolute;inset:0;width:100%;height:100%}
#metrics{position:absolute;bottom:8px;left:8px;padding:5px 10px;border-radius:7px;background:#081522cb;color:#7affbd;font-weight:600}
#metrics:empty{display:none}
button{cursor:pointer;color:white;background:#bc3141;font:600 14px system-ui;padding:10px 18px;border:0;border-radius:8px;margin:10px 12px 8px 0}
</style>
<div id="stage"><video playsinline muted autoplay hidden></video><canvas id="pose" hidden></canvas><img hidden alt="Server preview"><div id="metrics"></div></div>
<button>Start camera</button><span>Small video samples go to the app for counting.</span>
<script>
const $=q=>document.querySelector(q),v=$('video'),b=$('button'),msg=$('span'),pose=$('#pose'),out=$('img');
const c=document.createElement('canvas'),g=pose.getContext('2d');
const send=(type,data)=>parent.postMessage({isStreamlitMessage:true,type:'streamlit:'+type,...data},location.origin);
const report=value=>send('setComponentValue',{value,dataType:'json'});
new ResizeObserver(()=>send('setFrameHeight',{height:document.body.offsetHeight+3})).observe(document.body);
let stream,timer,id=0,ack=0,epoch=0,worker,ready=false,busy=false,mode=true,waitTimer,lastAck;
const links=[[11,12],[11,13],[13,15],[12,14],[14,16],[11,23],[12,24],[23,24],[23,25],[25,27],[24,26],[26,28],[27,31],[28,32]];
function draw(p){
 const w=pose.width,h=pose.height;
 g.clearRect(0,0,w,h);
 const visible=i=>p[i] && p[i].visibility>.48;
 g.lineCap='round';g.lineWidth=5;g.strokeStyle='#34fa56';
 for(const [i,j] of links)if(visible(i)&&visible(j)){
  g.beginPath();g.moveTo(w*p[i].x,h*p[i].y);g.lineTo(w*p[j].x,h*p[j].y);g.stroke();
 }
 g.fillStyle='#3343ff';
 for(const i of [0,2,5,7,8,...new Set(links.flat())])if(visible(i)){
  g.beginPath();g.arc(w*p[i].x,h*p[i].y,5,0,2*Math.PI);g.fill();
 }
}
function runner(){
 let detector;
 onmessage=async e=>{
  const {image,ts}=e.data;
  try{
   if(!image){
    const base='https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14';
    const {FilesetResolver,PoseLandmarker}=await import(base+'/vision_bundle.mjs');
    detector=await PoseLandmarker.createFromOptions(await FilesetResolver.forVisionTasks(base+'/wasm'),{
     baseOptions:{modelAssetPath:'https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task',delegate:'CPU'},
     runningMode:'VIDEO',numPoses:1,outputSegmentationMasks:false
    });
    postMessage({ready:true});
   }else{
    const r=detector.detectForVideo(image,ts);
    postMessage({points:r.landmarks[0]||[]});
   }
  }catch(e){console.warn('Pose overlay:',e.message);postMessage({error:true})}
  finally{image?.close()}
 };
}
function finishWorker(){
 clearTimeout(waitTimer);worker?.terminate();worker=null;ready=false;busy=false;draw([]);
}
function fallback(){
 finishWorker();msg.textContent='Local skeleton unavailable. End workout and turn off Fast live preview.';
}
function launch(){
 try{
  const url=URL.createObjectURL(new Blob(['('+runner.toString()+')()'],{type:'text/javascript'}));
  worker=new Worker(url);URL.revokeObjectURL(url);
  worker.onerror=fallback;
  worker.onmessage=({data})=>{
   if(data.error)return fallback();
   if(data.ready){ready=true;clearTimeout(waitTimer);msg.textContent='Live · On-device skeleton';return}
   busy=false;draw(data.points);
  };
  worker.postMessage({});waitTimer=setTimeout(fallback,60000);
 }catch(e){fallback()}
}
window.onmessage=e=>{
 if(e.source!==parent||e.data.type!=='streamlit:render')return;
 const a=e.data.args;
 mode=a.fast;
 if(!stream||a.session!==epoch)return;
 if(a.ack>ack){ack=a.ack;lastAck=Date.now()}
 $('#metrics').textContent=a.stats||'';
 if(!mode&&a.picture&&out.dataset.frame!==String(ack)){
  out.src='data:image/jpeg;base64,'+a.picture;out.hidden=false;
  out.dataset.frame=String(ack);msg.textContent='Server preview';
 }
};
function stop(note='Camera stopped',notify=true){
 epoch++; clearInterval(timer);finishWorker();out.hidden=pose.hidden=v.hidden=true;
 out.removeAttribute('src');delete out.dataset.frame;$('#metrics').textContent='';
 stream?.getTracks().forEach(t=>t.stop());stream=null;v.srcObject=null;
 b.textContent='Start camera';b.disabled=false;msg.textContent=note;
 if(notify)report({stopped:true});
}
b.onclick=async()=>{
 if(stream)return stop();
 const gen=++epoch;b.disabled=true;
 try{
  const s=await navigator.mediaDevices.getUserMedia({video:{width:{ideal:640},height:{ideal:480},facingMode:'user'},audio:false});
  if(gen!==epoch){s.getTracks().forEach(t=>t.stop());return}
  stream=s;v.srcObject=s;v.hidden=!mode;await v.play();
  if(gen!==epoch)return;
  pose.width=v.videoWidth;pose.height=v.videoHeight;pose.hidden=!mode;
  b.disabled=false;b.textContent='Stop camera';msg.textContent=mode?'Live · Loading skeleton…':'Waiting for processed video…';
  s.getVideoTracks()[0].onended=()=>stop();
  id=ack=0;lastAck=Date.now();
  if(mode)launch();
  let lastSample=0;
  timer=setInterval(()=>{
   if(Date.now()-lastAck>20000)return stop('No server response. Restart camera.');
   if(v.readyState<2||!v.videoWidth)return;
   if(ready&&!busy){
    busy=true;const current=worker;
    createImageBitmap(v).then(image=>{
     if(current!==worker){image.close();return}
     current.postMessage({image,ts:performance.now()},[image]);
    }).catch(()=>{if(current===worker)fallback()});
   }
   if(id-ack>=3||performance.now()-lastSample<115)return;
   lastSample=performance.now();
   const k=Math.min(1,(mode?480:640)/Math.max(v.videoWidth,v.videoHeight));
   c.width=Math.max(2,2*Math.round(v.videoWidth*k/2));c.height=Math.max(2,2*Math.round(v.videoHeight*k/2));
   c.getContext('2d').drawImage(v,0,0,c.width,c.height);
   report({session:epoch,id:++id,jpeg:c.toDataURL('image/jpeg',0.62).split(',')[1]});
  },60);
 }catch(e){stop('Camera error: '+e.name)}
};
window.addEventListener('pagehide',()=>stop('',false));
send('componentReady',{apiVersion:1});
</script>

'''


@st.cache_resource
def camera_component(html):
    folder = tempfile.TemporaryDirectory(prefix="gym_video_")
    Path(folder.name, "index.html").write_text(html, encoding="utf-8")
    component = components.declare_component("gym_processed_camera", path=folder.name)
    return component, folder


def close_camera():
    ctx = st.session_state.pop("_compat_camera", None)
    if ctx:
        cleanup = getattr(ctx.video_processor, "on_ended", None)
        if callable(cleanup):
            try:
                cleanup()
            except Exception as exc:
                print("Camera cleanup:", type(exc).__name__)


def process_picture(ctx, packet, exercise):
    jpeg = packet["jpeg"]
    if len(jpeg) > 600000:
        raise ValueError("Oversized frame")
    with Image.open(BytesIO(base64.b64decode(jpeg, validate=True)), formats=["JPEG"]) as img:
        if max(img.size) > 640:
            raise ValueError("Unexpected resolution")
        frame = av.VideoFrame.from_image(img.convert("RGB"))
    frame.pts = time.monotonic_ns() // 1000
    frame.time_base = Fraction(1, 1000000)
    if ctx.video_processor is None:
        ctx.video_processor = LiveProcessor()
        ctx.video_processor.set_exercise(exercise)
    # Reuse the original detector and return the actual annotated frame.
    annotated = ctx.video_processor.recv(frame)
    if st.session_state.get("fast_preview"):
        return None
    buf = BytesIO()
    annotated.to_image().save(buf, format="JPEG", quality=76)
    return base64.b64encode(buf.getvalue()).decode("ascii")


@st.fragment(run_every=0.8)
def compatibility_camera():
    state = st.session_state
    if not state.workout_started:
        return
    if "_compat_camera" not in state:
        state["_compat_camera"] = SimpleNamespace(
            state=SimpleNamespace(playing=False), video_processor=None,
            ack=0, session=0, picture=None, error=None)
    ctx = state["_compat_camera"]
    camera, _folder = camera_component(CAMERA_HTML)
    status_keys = {
        "Squats": ["depth_status"], "Push-ups": ["body_alignment", "hip_status"],
        "Shoulder Press": ["extension_status", "back_arch_status"],
        "Biceps Curls (Dumbbell)": ["swing_status", "shoulder_status"],
        "Lunges": ["balance_status"],
    }
    fast = state.get("fast_preview", True)
    parts = [f"Reps {state.reps}"]
    if ctx.state.playing:
        parts.extend(str(state[k]) for k in status_keys.get(state.exercise_type, [])
                     if state.get(k) not in ("N/A", None, ""))
    packet = camera(fast=fast, stats=" · ".join(parts) if fast else "", key=f"gym_{state.camera_id}", default=None, ack=ctx.ack,
                    session=ctx.session, picture=ctx.picture)
    if packet and packet.get("stopped"):
        ctx.state.playing = False
        ctx.ack, ctx.picture, ctx.error = 0, None, None
    elif packet and (packet.get("session"), packet.get("id")) != (ctx.session, ctx.ack):
        ctx.session, ctx.ack = packet["session"], packet["id"]
        try:
            ctx.picture = process_picture(ctx, packet, state.exercise_type)
            ctx.state.playing = True
            ctx.error = None
        except Exception as exc:
            if not ctx.error:
                import traceback
                traceback.print_exc()
            ctx.state.playing = False
            ctx.picture = None
            ctx.error = "Video processing failed (" + type(exc).__name__ + "). See app logs."
    if ctx.error:
        st.error(ctx.error)
    update_feedback(ctx)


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
    load_dotenv(dotenv_path=env_path)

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
            local_host = st.context.headers.get("Host", "").split(":")[0] in ("localhost", "127.0.0.1")
            compat = st.checkbox("Compatibility camera", value=not local_host,
                                 help="Use Streamlit to deliver processed video. Uncheck for WebRTC.")
            fast_view = st.checkbox("Fast live preview", value=True,
                                    help="Draw the skeleton on this device. Turn off for the original server overlay.") if compat else False
            plan_exercise = st.radio("Exercise", options=EXERCISE_OPTIONS, key="plan_exercise")
            plan_sets = st.number_input("Sets", min_value=1, max_value=50, key="plan_sets", step=1)

            plan_reps = st.number_input("Reps per Set", min_value=1, max_value=50, key="plan_reps", step=1)

            st.markdown("")

            start_session_button = st.button("Start Workout", width="stretch", key="start_session_button")

            if start_session_button:
                close_camera()
                st.session_state.use_compat = compat
                st.session_state.fast_preview = fast_view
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
                close_camera()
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
    elif st.session_state.get("use_compat"):
        compatibility_camera()
    else:
        # No external ICE lookup for a same-machine browser and Python server.
        local = st.context.headers.get("Host", "").split(":")[0] in ("localhost", "127.0.0.1")

        exercise = st.session_state.exercise_type

        def make_processor():
            processor = LiveProcessor()
            processor.set_exercise(exercise)
            return processor

        context = webrtc_streamer(
            key=f"exercise-analysis-{st.session_state.get('camera_id', 0)}",
            mode=WebRtcMode.SENDRECV,
            video_processor_factory=make_processor,
            rtc_configuration={"iceServers": []} if local else None,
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
    