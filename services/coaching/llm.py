from services.config.workout_config import PROMPT


class LLMCoach:
    def __init__(self, groq_client):
        self.client = groq_client
        self.history = []
        self.system_prompt = PROMPT

    def give_feedback(self, event, issue, exercise=None):
        prompt = f"Exercise: {exercise or 'unspecified'}. Event: {event}."
        if issue:
            prompt += f" Form issue: {issue}"
        prompt += " Give one short spoken sentence. Do not invent any movement or form issue."
        user = {"role": "user", "content": prompt}
        response = self.client.chat.completions.create(
            model="openai/gpt-oss-20b",
            messages=[{"role": "system", "content": self.system_prompt},
                      *self.history[-10:], user],
            temperature=0.4,
        )
        text = (response.choices[0].message.content or "").strip()
        if not text:
            raise ValueError("Empty coach response")
        self.history = self.history[-8:] + [user, {"role": "assistant", "content": text}]
        return text
