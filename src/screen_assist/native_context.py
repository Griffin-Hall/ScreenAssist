"""Session-local context for the Linux panel. No files or browser state."""
import base64
import io

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps


def _clock(seconds):
    return f"{seconds // 60}:{seconds % 60:02d}"


class Session:
    def __init__(self):
        self.clear()

    def clear(self):
        self.current = self.previous = self.anchor = None
        self.samples = []
        self.first = ""
        self.history = []

    def observe(self, image: Image.Image, seconds: int):
        self.current = image.convert("RGB")
        self.current.thumbnail((1920, 1080))
        probe = self.current.resize((128, 72), Image.Resampling.BILINEAR)
        if self.previous is not None:
            diff = ImageChops.difference(probe, self.previous)
            if sum(diff.convert("L").histogram()[17:]) < 47:
                return
        self.previous = probe
        self.samples.append((seconds, ImageOps.pad(self.current, (640, 360))))
        if len(self.samples) > 6:
            # Retain the beginning, last question and two most recent changes.
            gaps = [(self.samples[i + 1][0] - self.samples[i - 1][0], i)
                    for i in range(1, len(self.samples) - 2)
                    if self.samples[i] is not self.anchor]
            self.samples.pop(min(gaps)[1])

    def remember(self, question, answer):
        if not self.first:
            self.first = question
        self.history.extend([{"role": "user", "text": question},
                             {"role": "assistant", "text": answer[:4000]}])
        self.history = self.history[-10:]

    def question(self, message, agent, model, seconds):
        turn = dict(message=message, agent=agent, model=model,
                    first_question=self.first, history=self.history.copy())
        if self.current is None:
            return turn
        earlier = self.samples[:-1]
        sheet = Image.new("RGB", (1920, 1112 + ((len(earlier) + 2) // 3) * 392), "#181b22")
        draw = ImageDraw.Draw(sheet)
        font = ImageFont.load_default(size=22)
        draw.text((10, 4), "CURRENT  " + _clock(seconds), font=font)
        sheet.paste(ImageOps.pad(self.current, (1920, 1080)), (0, 32))
        for i, sample in enumerate(earlier):
            t, image = sample
            x, y = i % 3 * 640, 1112 + i // 3 * 392
            label = "EARLIER  " + _clock(t)
            if sample is self.anchor:
                label += "   Last question"
            draw.text((x + 10, y + 4), label, font=font)
            sheet.paste(image, (x, y + 32))
        self.anchor = self.samples[-1]
        buf = io.BytesIO()
        sheet.save(buf, "JPEG", quality=85)
        turn["screenshot_b64"] = base64.b64encode(buf.getvalue()).decode("ascii")
        return turn
