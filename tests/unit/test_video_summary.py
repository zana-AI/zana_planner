from services import video_summary


def test_summary_cache_varies_by_language_and_caption_revision(monkeypatch):
    stored = {}
    prompts = []

    class Repo:
        def get_latest_artifact(self, content_id, artifact_type):
            return stored.get((content_id, artifact_type))

        def add_artifact(self, content_id, artifact_type, artifact_format, payload, model_name=None):
            stored[(content_id, artifact_type)] = {"payload_json": payload}

    def generate(prompt):
        prompts.append(prompt)
        return "Summary of the caption text.", "test-model"

    monkeypatch.setattr(video_summary, "LearningPipelineRepository", Repo)
    monkeypatch.setattr(video_summary, "_generate_summary", generate)
    captions = {"cues": [{"text": "Bonjour tout le monde."}, {"text": "Bonjour tout le monde."}]}
    for language in ("fa", "fa", "en"):
        assert video_summary.build_video_summary("id", language, captions)
    assert len(prompts) == 2
    assert "Persian" in prompts[0]
    assert "English" in prompts[1]
    assert prompts[0].count("Bonjour tout le monde.") == 1
    captions["cues"].append({"text": "New information."})
    assert video_summary.build_video_summary("id", "fa", captions)
    assert len(prompts) == 3
