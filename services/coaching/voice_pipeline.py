import time
from threading import Thread
from queue import SimpleQueue, Empty


class VoicePipeline:
    """One session per workout. Only the Streamlit thread reads or writes UI state."""

    def __init__(self, llm, tts):
        self.llm = llm
        self.tts = tts
        self.results = SimpleQueue()
        self.busy = False
        self.pending = None
        self.finished = False
        self.next_tip = 0
        self.closed = False

    def close(self):
        self.closed = True
        self.pending = None

    def _find_form_issue(self, exercise, metrics):
        if metrics.get("issue"):
            return metrics["issue"]
        if exercise == "Squats":
            if metrics.get("depth_status") == "TOO HIGH":
                return "Squat depth is too high."
            angle = metrics.get("back_angle")
            if isinstance(angle, (int, float)) and 0 < angle < 130:
                return "Leaning too far forward."
        checks = {
            "Push-ups": [
                ("body_alignment", "Poor Form", "Body is not straight."),
                ("hip_status", "SAGGING", "Hips are sagging."),
                ("hip_status", "PIKED UP", "Hips are too high.")],
            "Biceps Curls (Dumbbell)": [
                ("swing_status", "SWINGING", "Torso is swinging."),
                ("shoulder_status", "ELBOW DRIFTING", "Elbow is drifting.")],
            "Shoulder Press": [
                ("back_arch_status", "Excessive Arch", "Excessive lower back arch."),
                ("back_arch_status", "Slight Arch", "Slight back arch. Brace the core.")],
            "Lunges": [("balance_status", "OFF BALANCE", "Losing balance during the lunge.")],
        }
        for field, value, tip in checks.get(exercise, ()):
            if metrics.get(field) == value:
                return tip
        return None

    def process_event(self, event, exercise, metrics):
        # metrics.py calls this several times per tick. Coalesce before starting work.
        if self.closed or self.finished:
            return
        issue = None
        if event == "workout_completed":
            self.finished = True
        elif event not in ("workout_started", "set_completed"):
            if self.busy or self.pending or time.monotonic() < self.next_tip:
                return
            issue = self._find_form_issue(exercise, metrics)
            if not issue:
                return
        self.pending = (event, exercise, issue)

    def _generate(self, event, exercise, issue):
        try:
            try:
                text = self.llm.give_feedback(event, issue, exercise)
            except Exception as exc:
                self.results.put(("error", "Groq: " + type(exc).__name__))
                return
            if self.closed:
                return
            self.results.put(("text", text))
            try:
                audio = self.tts.speak(text)
                if audio:
                    self.results.put(("audio", audio))
            except Exception as exc:
                self.results.put(("error", "Voice: " + type(exc).__name__))
        finally:
            self.results.put(("done", None))

    def tick(self, state):
        if self.closed:
            return
        while True:
            try:
                kind, value = self.results.get_nowait()
            except Empty:
                break
            if kind == "done":
                self.busy = False
            elif kind == "error":
                state["coach_error"] = value
            elif kind == "text":
                state.update(coach_feedback=value, audio_to_play=None, coach_error=None)
            elif kind == "audio":
                state["audio_to_play"] = value
        if self.pending and not self.busy:
            args, self.pending = self.pending, None
            self.busy = True
            self.next_tip = time.monotonic() + 12
            Thread(target=self._generate, args=args, daemon=True).start()
