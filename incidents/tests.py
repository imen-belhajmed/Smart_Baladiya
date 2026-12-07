import json
import os
from datetime import datetime
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase
from PIL import Image

from .classifier import classer_image
from .doublons import _comparer_par_ia


class GroqIncidentAITests(SimpleTestCase):
    def test_classifier_uses_groq_and_returns_validated_category(self):
        image = Image.new("RGB", (8, 8), color="red")
        upload = BytesIO()
        image.save(upload, format="PNG")
        upload.seek(0)
        response = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content=json.dumps(
                            {
                                "categorie": "pothole",
                                "confiance": 94,
                                "explication": "Chaussée endommagée.",
                            }
                        )
                    )
                )
            ]
        )

        with patch("incidents.classifier.VISION_MODEL", "qwen/qwen3.8-27b"):
            with patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}):
                with patch("incidents.classifier.Groq") as groq:
                    groq.return_value.chat.completions.create.return_value = response
                    result = classer_image(upload)

        self.assertEqual(result["cle"], "pothole")
        self.assertEqual(result["confiance"], 94)
        request = groq.return_value.chat.completions.create.call_args.kwargs
        self.assertEqual(request["model"], "qwen/qwen3.8-27b")
        self.assertTrue(
            request["messages"][0]["content"][1]["image_url"]["url"].startswith(
                "data:image/jpeg;base64,"
            )
        )

    def test_duplicate_check_caps_groq_vision_request_at_three_images(self):
        incident = SimpleNamespace(
            titre="Damaged sidewalk",
            description="A broken sidewalk tile.",
        )
        candidates = [
            (
                index,
                SimpleNamespace(
                    titre=f"Nearby issue {index}",
                    description="A nearby report.",
                    date_signalement=datetime(2026, 1, index + 1),
                ),
                b"candidate image",
            )
            for index in range(4)
        ]
        response = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content=json.dumps(
                            {
                                "correspondance": 1,
                                "confiance": 90,
                                "explication": "Same location and issue.",
                            }
                        )
                    )
                )
            ]
        )

        with patch("incidents.doublons.VISION_MODEL", "qwen/qwen3.8-27b"):
            with patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}):
                with patch("incidents.doublons._reduire", return_value=b"jpeg"):
                    with patch("incidents.doublons.Groq") as groq:
                        groq.return_value.chat.completions.create.return_value = response
                        result = _comparer_par_ia(
                            incident,
                            b"source image",
                            candidates,
                        )

        self.assertEqual(result, (1, 90, "Same location and issue."))
        parts = groq.return_value.chat.completions.create.call_args.kwargs[
            "messages"
        ][0]["content"]
        image_parts = [part for part in parts if part["type"] == "image_url"]
        self.assertEqual(len(image_parts), 3)
