# Real-Time AI Workout Assistant

A webcam-based workout coach that counts reps, tracks sets, and speaks short form cues while you exercise. Choose one of five exercises, set a target, and start the camera. Coaching begins with the first live video frame.

**Python 3.12** · **Streamlit** · **MediaPipe** · **WebRTC** · **Groq** · **gTTS** · **SQLite**

[Quick start](#quick-start) · [Supported exercises](#supported-exercises) · [How it works](#how-it-works) · [Troubleshooting](#troubleshooting)

## A workout in practice

Suppose you plan **3 sets of 10 squats**. The sidebar shows your total reps, your progress through the current set, and the number of sets completed. If the detector flags a shallow squat, the coach can give you a short spoken cue so you can keep your eyes off the screen.

After the tenth rep, the app records the completed set and its duration in your workout history. Select **End Workout** to close the camera view and clear the current coaching text and audio.

## Supported exercises

| Exercise | What the app tracks | What can trigger a form cue |
| --- | --- | --- |
| Squats | Knee angle, back angle, depth | Shallow depth or excessive forward lean |
| Push-ups | Elbow angle, body alignment, hip position | Sagging or raised hips, poor alignment |
| Dumbbell biceps curls | Elbow angle, shoulder stability, torso movement | Torso swing or elbow drift |
| Shoulder press | Elbow angle, arm extension, back arch | Excessive or slight back arch |
| Lunges | Front knee angle, torso angle, balance | Loss of balance |

## Quick start

These commands use **Windows with Git Bash**. You'll need [Git](https://git-scm.com/downloads), [uv](https://docs.astral.sh/uv/getting-started/installation/), a webcam, and a browser with camera access. For spoken AI coaching, you'll also need an internet connection and a [Groq API key](https://console.groq.com/keys).

### 1. Clone the repository

```bash
git clone https://github.com/maivee-rahman/realtime-ai-workout-assistant.git
cd realtime-ai-workout-assistant
```

### 2. Install the dependencies

```bash
uv venv --python 3.12
source .venv/Scripts/activate
uv pip install -r requirements.txt
```

### 3. Configure coaching

Create a file named `.env` beside `main.py`. If the repository includes `.env.example`, you can copy it as a starting point. Add your own key in place of the placeholder.

```dotenv
GROQ_API_KEY=your_groq_api_key_here
```

Keep the real key in your local `.env`. Leave only a placeholder in `.env.example`. The app can still count reps without a key.

### 4. Start the app

```bash
uv run streamlit run main.py
```

Open the local URL printed in the terminal, usually [localhost:8501](http://localhost:8501). Sign in, choose your exercise, sets, and reps, then select **Start Workout**. Press **START** in the camera panel and allow camera access. No separate coach button is needed.

For a quick check, set a target of **1 set of 3 reps**. Keep the joints involved in the exercise visible. Watch for the counter to advance, then end the workout and check the history table.

## How it works

MediaPipe estimates body landmarks from the video. Exercise-specific Python rules use those landmarks to count reps and flag form issues. The language model turns a workout event and any detected issue into a short coaching message.

```mermaid
flowchart TD
    A[Webcam via WebRTC] --> B[MediaPipe pose landmarks]
    B --> C[Exercise rules and rep counter]
    C --> D[Live metrics in Streamlit]
    C --> E[Completed sets in SQLite]
    C --> F[Workout events and form flags]
    F --> G[Groq coaching response]
    G --> H[On-screen feedback]
    G --> I[Spoken feedback via gTTS]
```

### Keeping the camera responsive

- **Camera first.** The coach waits for processed frames so it can stay quiet while the camera connects.
- **Background requests.** A worker handles Groq and speech generation while Streamlit refreshes progress independently.
- **Fewer interruptions.** Routine form cues have a 12-second cooldown. When the final set also finishes the workout, the completion message takes priority.
- **Text fallback.** The app displays the coaching message even if speech generation fails.

## Code guide

| File | Responsibility |
| --- | --- |
| `main.py` | Workout controls, camera lifecycle, and live display |
| `services/vision/exercise_video_processor.py` | Video frame processing and exercise metrics |
| `services/tracking/metrics.py` | Rep and set progress, workout events, and completed-set logging |
| `services/coaching/voice_pipeline.py` | Form checks, event priority, cooldowns, and background work |
| `services/coaching/llm.py` | Coaching prompts and Groq requests using `openai/gpt-oss-20b` |
| `services/coaching/tts.py` | Conversion of coaching text to MP3 audio |
| `services/config/workout_config.py` | Exercise options, metric fields, and system prompt |

## Data and limitations

When you run the app on localhost, video processing runs on your machine. The coaching code sends text to Groq, including the exercise, workout event, detected issue, and recent coaching context. gTTS receives the feedback text for speech synthesis. Neither coaching service receives webcam frames from this pipeline.

The local SQLite database, `data.db`, holds account and workout records. Keep it out of version control along with `.env`.

Camera angle, lighting, and occluded joints can affect counts and form flags. The app cannot assess pain or injury risk. Treat its feedback as an estimate.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Camera stays on the loading screen | Allow camera access, close other apps using the webcam, and retry from `localhost`. |
| Reps count but the coach stays silent | Check the on-screen message, browser audio permissions, and network connection. Try the audio player's play button. |
| Groq reports `AuthenticationError` | Check the key in `.env`, make sure an old shell variable isn't overriding it, and restart Streamlit. |
| MediaPipe reports a DLL initialization error on Windows | Keep the MediaPipe import before PyArrow in `main.py` and use the project dependency versions. |

## Credits

Adapted by [Md Maivee Rahman](https://github.com/maivee-rahman) from a mentor-provided AI Gym Coach project. This version adds camera-triggered coaching, background voice generation, and workout-session cleanup.
