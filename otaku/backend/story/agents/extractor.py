"""The extractor agent's job, built from the story as it stands
(`build_extractor_job`)."""

from otaku.agents.extractor.job import ExtractionSettings, ExtractorJob
from otaku.backend.app.core.services import App
from otaku.settings.state import ModelRole


def build_extractor_job(app: App, story_id: int, *, force: bool = False) -> ExtractorJob:
    """The extractor agent's job for a story as it stands: the story, the
    model extraction asks, and the extraction settings — the one composer,
    so a turn's pass and a forced one never disagree on it."""
    config, prompts = app._config(), app._prompts()
    extraction = app._model(ModelRole.EXTRACTION)
    return ExtractorJob(
        provider=extraction.provider if extraction is not None else "",
        model=extraction.name if extraction is not None else "",
        force=force,
        story_id=story_id,
        settings=ExtractionSettings(
            extract_template=prompts.extract_prompt,
            scene_history_template=prompts.scene_history_prompt,
            journal_history_template=prompts.journal_history_prompt,
            settle=config.settle_messages,
            min_chars=config.scene_min_chars,
            min_messages=config.scene_min_messages,
        ),
    )
