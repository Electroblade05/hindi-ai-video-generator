import os
import streamlit as st

from config import (
    FEMALE_HINDI_VOICE,
    MALE_HINDI_VOICE,
    FEMALE_ENGLISH_VOICE,
    MALE_ENGLISH_VOICE,
    OUTPUT_DIR,
    IMAGES_DIR,
    AUDIO_DIR,
    SCENES_DIR,
    CAPTIONS_DIR,
    FINAL_DIR,
)

from tts import generate_voice

from image_generator import generate_scene_image

from video_generator import (
    get_media_duration,
    create_motion_scene,
)

def choose_motion_effect(prompt, narration):
    combined = (str(prompt) + " " + str(narration)).lower()
    if any(word in combined for word in ("vast", "entire", "whole planet", "universe", "scale", "far away", "overview")):
        return "zoom_out"
    if any(word in combined for word in ("detail", "close-up", "close up", "focus", "reveal", "discover", "approach")):
        return "zoom_in"
    if any(word in combined for word in ("journey", "travels", "moving across", "orbit", "passes", "through space", "across")):
        return "pan_right"
    return "zoom_in"

from captions import (
    create_scene_srt,
    combine_srt_files,
)

from renderer import (
    concatenate_videos,
    concatenate_audio,
    mux_audio,
    burn_captions,
    loop_video_to_duration,
    create_thumbnail_from_video,
    create_thumbnail_from_image,
)

from runway_video import generate_runway_video
from stock_media import search_pixabay, download_stock_media
from source_analyzer import assess_uploaded_image, create_scene_plan


@st.cache_data(ttl=86400, show_spinner=False)
def cached_pixabay_search(query, api_key, media_type):
    return search_pixabay(query, api_key, media_type)


def get_app_secret(name):
    value = os.getenv(name)
    if value:
        return value
    try:
        return st.secrets.get(name, "")
    except Exception:
        return ""

from utils import (
    clean_output,
    create_directories,
)


# ============================================================
# PAGE CONFIG
# ============================================================

st.set_page_config(
    page_title="Hinglish AI Video Generator",
    page_icon="🎬",
    layout="wide",
)


# ============================================================
# HEADER
# ============================================================

st.title("🎬 Hinglish AI Video Generator")

st.markdown(
    """
Create videos using Hinglish or English narration and your choice of visual style.

Choose between real AI-generated video, your current image-animation workflow, licensed stock media, or a hybrid scene-by-scene workflow.

The app creates:

🎙️ Selected-language voice  
🎥 AI video, animated images, or stock footage  
💬 Captions  
🎬 Final MP4
"""
)

st.info(
    "Enter narration manually, or paste a supported YouTube URL to analyse its transcript "
    "and automatically build a fresh scene plan."
)


# ============================================================
# SIDEBAR
# ============================================================

st.sidebar.header("⚙️ Video Settings")


# ============================================================
# ASPECT RATIO
# ============================================================

aspect_ratio = st.sidebar.selectbox(
    "Aspect Ratio",
    [
        "9:16 Shorts",
        "16:9 YouTube",
    ],
)


if aspect_ratio == "9:16 Shorts":
    width = 1080
    height = 1920
else:
    width = 1280
    height = 720


# ============================================================
# LANGUAGE AND VOICE
# ============================================================

language = st.sidebar.selectbox("Narration Language", ["Hinglish", "English"])

if language == "Hinglish":
    voice_option = st.sidebar.selectbox("Voice", ["Female (Hindi)", "Male (Hindi)"])
    selected_voice = FEMALE_HINDI_VOICE if voice_option == "Female (Hindi)" else MALE_HINDI_VOICE
    narration_label = "Hinglish Narration"
    narration_placeholder = "Socho agar Earth ke paas ek nahi, balki two moons hote. The night sky would look different."
else:
    voice_option = st.sidebar.selectbox("Voice", ["Female (English)", "Male (English)"])
    selected_voice = FEMALE_ENGLISH_VOICE if voice_option == "Female (English)" else MALE_ENGLISH_VOICE
    narration_label = "English Narration"
    narration_placeholder = "Imagine Earth had not one moon, but two. The night sky would look completely different."


# ============================================================
# VIDEO PRODUCTION MODE
# ============================================================

production_mode = st.sidebar.selectbox(
    "Video Production Mode",
    [
        "Image Animation (Current project)",
        "Real AI Video (Runway API)",
        "Stock Media (Pixabay)",
        "Hybrid (Automatic Mix)",
    ],
    help="Hybrid automatically mixes Pixabay stock video, stock images, generated image animation, and Runway AI-video segments within each narration scene.",
)

runway_api_key = get_app_secret("RUNWAYML_API_SECRET")
pixabay_api_key = get_app_secret("PIXABAY_API_KEY")

ai_clip_duration = st.sidebar.selectbox(
    "AI video clip length",
    [5, 10, 15],
    index=0,
    help="Each AI-video scene is generated as a real moving clip, then fitted to the narration length.",
)

if production_mode == "Real AI Video (Runway API)":
    st.sidebar.warning(
        "Runway is a paid API. A parent/guardian should manage paid access and the API key. "
        "The app will show an estimate and require confirmation before generating."
    )
elif production_mode == "Stock Media (Pixabay)":
    st.sidebar.info("Pixabay mode needs PIXABAY_API_KEY in Streamlit secrets.")
elif production_mode == "Hybrid (Automatic Mix)":
    st.sidebar.info(
        "Automatic mode: each scene is split into short visual segments and mixed from "
        "Pixabay stock video, generated image animation, Runway AI video, and Pixabay stock images. "
        "No per-scene source selection is needed."
    )


# VIDEO VISUAL STYLE
# ============================================================

video_style = st.sidebar.selectbox(
    "Video Style",
    ["Cinematic", "2D Animated Explainer"],
    help="2D mode creates AI-generated keyframes with transitions; it is not full character-rig animation.",
)

if video_style == "2D Animated Explainer":
    style_prompt = (
        "polished 2D animated science explainer illustration, "
        "clean hand-drawn cartoon artwork, bold readable shapes, "
        "layered illustrated background, cohesive color palette, "
        "consistent visual design, educational animation aesthetic, "
        "no text, no labels, no watermark"
    )
else:
    style_prompt = (
        "cinematic realistic science documentary frame, "
        "dramatic natural lighting, detailed textures, "
        "professional film composition, no text, no watermark"
    )


# ============================================================
# SPEECH RATE
# ============================================================

speech_rate = st.sidebar.selectbox(
    "Speech Rate",
    [
        "-15%",
        "-10%",
        "-5%",
        "+0%",
        "+5%",
        "+10%",
        "+15%",
    ],
    index=2,
)


voice_pitch = st.sidebar.selectbox(
    "Voice Pitch",
    ["-4Hz", "-2Hz", "+0Hz", "+2Hz", "+4Hz"],
    index=2,
)


# ============================================================
# CAPTIONS
# ============================================================

caption_enabled = st.sidebar.checkbox(
    "Enable captions",
    value=True,
)


# ============================================================
# THUMBNAIL SETTINGS
# ============================================================

thumbnail_mode = st.sidebar.selectbox(
    "Thumbnail",
    ["Automatic frame", "AI-generated design", "Both"],
    help="Create a PNG thumbnail from the finished video, generate a custom AI design, or create both.",
)

thumbnail_title = st.sidebar.text_input(
    "Thumbnail title (optional)",
    value="",
    max_chars=70,
    help="Short titles work best. Leave blank for a clean image without text.",
)


# ============================================================
# IMAGE MODE
# ============================================================

image_mode = st.sidebar.selectbox(
    "AI Image Provider",
    [
        "Cloudflare Workers AI",
        "Remote Stable Diffusion API",
    ],
)

# ============================================================
# LOCAL IMAGE SERVER
# ============================================================

local_endpoint = ""


if image_mode == "Remote Stable Diffusion API":

    local_endpoint = st.sidebar.text_input(
        "Public Stable Diffusion API URL",
        value="",
        placeholder="https://your-public-api.example.com",
        help="Use a publicly reachable HTTPS URL. localhost and 127.0.0.1 will not work from hosted Streamlit.",
    ).strip()

    st.sidebar.info(
        "A hosted Streamlit app cannot reach Stable Diffusion running only on your phone or PC. "
        "Expose the API securely through a public HTTPS tunnel, or choose Cloudflare Workers AI."
    )


# ============================================================
# SCENE COUNT
# ============================================================

st.subheader("🔗 Optional source video")
source_url = st.text_input(
    "Paste a YouTube video URL (optional)",
    placeholder="https://www.youtube.com/watch?v=...",
    help="The app analyses accessible captions/transcript. It does not download or copy the source video.",
)
source_adaptation = st.selectbox(
    "How should the new video use the source?",
    [
        "Original explainer (same topic)",
        "Scene-by-scene adaptation (new narration and visuals)",
    ],
    help="Both options create a new video. The second follows the broad sequence of ideas, not copied dialogue or exact shots.",
)

scene_count = st.number_input(
    "Number of scenes",
    min_value=1,
    max_value=30,
    value=5,
    step=1,
)


# ============================================================
# SCENE INPUT
# ============================================================

scenes = []


for i in range(int(scene_count)):

    st.subheader(f"🎥 Scene {i + 1}")

    col1, col2 = st.columns(2)

    with col1:

        prompt = st.text_area(
            "Visual Prompt",
            key=f"prompt_{i}",
            height=160,
            placeholder=(
                "Cinematic realistic Earth from space, "
                "two moons visible, dramatic sunlight, "
                "deep blue atmosphere, realistic "
                "astronomy documentary frame"
            ),
        )

    with col2:

        narration = st.text_area(
            narration_label,
            key=f"narration_{i}",
            height=160,
            placeholder=narration_placeholder,
        )

    effect = "auto"

    if production_mode == "Hybrid (Automatic Mix)":
        scene_visual_mode = "Hybrid (Automatic Mix)"
    elif production_mode == "Real AI Video (Runway API)":
        scene_visual_mode = "AI Video (Runway)"
    elif production_mode == "Stock Media (Pixabay)":
        scene_visual_mode = "Stock Media (Pixabay)"
    else:
        scene_visual_mode = "Image Animation"

    uploaded_file = st.file_uploader(
        "Optional scene image (the AI will use it only if it fits)",
        type=["png", "jpg", "jpeg", "webp"],
        key=f"upload_{i}",
    )

    scenes.append(
        {
            "prompt": prompt,
            "narration": narration,
            "effect": effect,
            "uploaded_file": uploaded_file,
            "visual_mode": scene_visual_mode,
        }
    )


# ============================================================
# API VALIDATION AND COST NOTICE
# ============================================================

ai_scene_count = sum(1 for scene in scenes if scene["visual_mode"] == "AI Video (Runway)")
hybrid_scene_count = sum(1 for scene in scenes if scene["visual_mode"] == "Hybrid (Automatic Mix)")
stock_scene_count = sum(1 for scene in scenes if scene["visual_mode"] == "Stock Media (Pixabay)")

# Estimate one Runway clip for every four Hybrid segments.
hybrid_ai_clip_estimate = 0
for scene in scenes:
    if scene["visual_mode"] == "Hybrid (Automatic Mix)":
        estimated_seconds = max(1.0, len(scene["narration"].split()) / 2.5)
        segment_count = max(8, int((estimated_seconds + 5.99) // 6))
        hybrid_ai_clip_estimate += (segment_count + 3) // 4

total_ai_clip_estimate = ai_scene_count + hybrid_ai_clip_estimate
paid_ai_permission = False
if total_ai_clip_estimate:
    estimated_usd = total_ai_clip_estimate * ai_clip_duration * 0.09
    st.warning(
        f"Estimated Runway usage: about ${estimated_usd:.2f} USD for "
        f"up to {total_ai_clip_estimate} AI-video clip(s), before tax. "
        "Hybrid estimates are based on narration length and may vary. "
        "This estimate uses Kling 3.0 Standard at $0.09 per generated second. "
        "Actual billing is controlled by the provider."
    )
    paid_ai_permission = st.checkbox(
        "I have parent/guardian permission to use paid Runway video generation.",
        value=False,
    )

if stock_scene_count or hybrid_scene_count:
    st.caption(
        "Pixabay stock mode needs PIXABAY_API_KEY in Streamlit secrets. "
        "Contributor/source attribution will be shown with the finished video."
    )


# GENERATE BUTTON
# ============================================================

generate = st.button(
    "🚀 Generate Video",
    type="primary",
    use_container_width=True,
)


# ============================================================
# GENERATION
# ============================================================

if generate:

    # If a source URL is supplied, build all scenes from its accessible transcript.
    if source_url.strip():
        try:
            st.info("Analysing source video transcript and building your scene plan...")
            cloudflare_account_id = get_app_secret("CLOUDFLARE_ACCOUNT_ID")
            cloudflare_api_token = get_app_secret("CLOUDFLARE_API_TOKEN")
            planned_scenes, source_video_id = create_scene_plan(
                url=source_url.strip(),
                adaptation=source_adaptation,
                language=language,
                scene_count=int(scene_count),
                account_id=cloudflare_account_id,
                api_token=cloudflare_api_token,
            )
            uploaded_scene_files = [scene.get("uploaded_file") for scene in scenes]
            scenes = [
                {
                    "prompt": item["prompt"],
                    "narration": item["narration"],
                    "effect": "auto",
                    "uploaded_file": uploaded_scene_files[scene_index] if scene_index < len(uploaded_scene_files) else None,
                    "visual_mode": "Hybrid (Automatic Mix)" if production_mode == "Hybrid (Automatic Mix)" else (
                        "AI Video (Runway)" if production_mode == "Real AI Video (Runway API)" else (
                            "Stock Media (Pixabay)" if production_mode == "Stock Media (Pixabay)" else "Image Animation"
                        )
                    ),
                }
                for scene_index, item in enumerate(planned_scenes)
            ]
            st.success(f"Source analysed. Created {len(scenes)} original scenes from video ID {source_video_id}.")
            for scene_index, planned in enumerate(scenes, start=1):
                with st.expander(f"Review generated Scene {scene_index}", expanded=False):
                    st.write("**Visual prompt**")
                    st.write(planned["prompt"])
                    st.write("**Narration**")
                    st.write(planned["narration"])
        except Exception as error:
            st.error(f"Source-video analysis failed: {error}")
            st.stop()

    # ========================================================
    # VALIDATION
    # ========================================================

    for index, scene in enumerate(scenes):

        number = index + 1

        narration = scene["narration"].strip()
        prompt = scene["prompt"].strip()

        if not narration:

            st.error(
                f"Scene {number}: {language} narration is empty."
            )

            st.stop()

        visual_mode = scene["visual_mode"]
        is_hybrid = visual_mode == "Hybrid (Automatic Mix)"

        if not prompt:
            st.error(f"Scene {number}: Visual prompt is empty.")
            st.stop()

        if visual_mode == "AI Video (Runway)" or is_hybrid:
            if not runway_api_key:
                st.error("Runway API key missing. Add RUNWAYML_API_SECRET to Streamlit secrets.")
                st.stop()

        if visual_mode == "Stock Media (Pixabay)" or is_hybrid:
            if not pixabay_api_key:
                st.error("Pixabay API key missing. Add PIXABAY_API_KEY to Streamlit secrets.")
                st.stop()

        if (visual_mode == "Image Animation" or is_hybrid) and image_mode == "Remote Stable Diffusion API":
            if not local_endpoint:
                st.error("Enter a public HTTPS Stable Diffusion API URL, or select Cloudflare Workers AI.")
                st.stop()
            if "127.0.0.1" in local_endpoint or "localhost" in local_endpoint:
                st.error("A hosted Streamlit app cannot use localhost. Enter a publicly reachable HTTPS endpoint.")
                st.stop()

    if total_ai_clip_estimate and not paid_ai_permission:
        st.error("Please confirm parent/guardian permission before using the paid Runway API.")
        st.stop()

    # ========================================================
    # CLEAN OLD OUTPUT
    # ========================================================

    try:

        clean_output()
        create_directories()

    except Exception as error:

        st.error(
            "Could not prepare output directories:\n"
            + str(error)
        )

        st.stop()

    # ========================================================
    # ARRAYS
    # ========================================================

    scene_videos = []
    audio_files = []
    subtitle_files = []
    scene_durations = []
    stock_attributions = []

    progress = st.progress(0)

    status = st.empty()

    # ========================================================
    # PROCESS EACH SCENE
    # ========================================================

    for index, scene in enumerate(scenes):

        number = index + 1

        status.write(
            f"### Processing Scene {number}/{len(scenes)}"
        )

        # ====================================================
        # PATHS
        # ====================================================

        image_path = os.path.join(
            IMAGES_DIR,
            f"scene_{number:02d}.png",
        )
        frame_paths = [
            os.path.join(IMAGES_DIR, f"scene_{number:02d}_frame_{frame:02d}.png")
            for frame in range(1, 8)
        ]

        audio_path = os.path.join(
            AUDIO_DIR,
            f"scene_{number:02d}.mp3",
        )

        scene_video = os.path.join(
            SCENES_DIR,
            f"scene_{number:02d}.mp4",
        )

        subtitle_path = os.path.join(
            CAPTIONS_DIR,
            f"scene_{number:02d}.srt",
        )

        # ====================================================
        # IMAGE
        # ====================================================

        if scene["visual_mode"] == "Image Animation":
            status.write(f"### Scene {number}: Creating image animation frames...")
            try:
                final_visual_prompt = scene["prompt"].strip() + ", " + style_prompt
                uploaded = scene.get("uploaded_file")
                use_uploaded_image = False
                if uploaded is not None:
                    status.write(f"### Scene {number}: Checking whether your uploaded image fits...")
                    try:
                        suitable, image_reason = assess_uploaded_image(
                            uploaded_file=uploaded,
                            scene_prompt=scene["prompt"],
                            narration=scene["narration"],
                            account_id=get_app_secret("CLOUDFLARE_ACCOUNT_ID"),
                            api_token=get_app_secret("CLOUDFLARE_API_TOKEN"),
                        )
                        if suitable:
                            from image_generator import save_uploaded_image
                            save_uploaded_image(uploaded, image_path)
                            frame_paths = [image_path]
                            use_uploaded_image = True
                            st.success(f"Uploaded image accepted for Scene {number}: {image_reason}")
                        else:
                            st.info(f"Uploaded image skipped for Scene {number}: {image_reason}. Generating a better match.")
                    except Exception as analysis_error:
                        st.warning(f"Image analysis unavailable; the upload will not be used. Generating a new image instead. {analysis_error}")

                if use_uploaded_image:
                    pass
                else:
                    frame_motion = [
                        "establishing wide view, opening composition",
                        "camera moves slightly closer, subject remains identical",
                        "subject shifts subtly to the right, same environment",
                        "new intermediate pose, preserve character and object design",
                        "camera gently moves around the same subject",
                        "subject continues the same action, consistent lighting",
                        "settling final composition, same scene and visual identity",
                    ]
                    for frame_index, frame_path in enumerate(frame_paths):
                        status.write(
                            f"### Scene {number}: Generating animation keyframe {frame_index + 1}/7..."
                        )
                        frame_prompt = (
                            final_visual_prompt
                            + ". Sequential animation keyframe " + str(frame_index + 1) + " of 7. "
                            + "Maintain the same main subject, silhouette, colors, art style, scale, "
                            + "lighting and background continuity. "
                            + frame_motion[frame_index]
                            + ". Change only pose, camera framing or small action details."
                        )
                        generate_scene_image(
                            mode=image_mode,
                            prompt=frame_prompt,
                            output_path=frame_path,
                            width=width,
                            height=height,
                            uploaded_file=None,
                            local_endpoint=local_endpoint,
                        )
                    from PIL import Image
                    Image.open(frame_paths[0]).convert("RGB").save(image_path, format="PNG")
            except Exception as error:
                st.error(
                    f"Scene {number} image generation failed:\n"
                    + str(error)
                )
                st.stop()

            st.image(
                image_path,
                caption=f"Scene {number} image preview",
                width="stretch",
            )

        # TTS
        # ====================================================

        status.write(
            f"### Scene {number}: Creating {language} narration..."
        )

        try:

            generate_voice(
                text=scene["narration"],
                output_path=audio_path,
                voice=selected_voice,
                rate=speech_rate,
                pitch=voice_pitch,
            )

        except Exception as error:

            st.error(
                f"Scene {number} {language} TTS failed:\n"
                + str(error)
            )

            st.stop()

        audio_files.append(audio_path)

        # ====================================================
        # AUDIO DURATION
        # ====================================================

        try:

            duration = get_media_duration(
                audio_path
            )

        except Exception as error:

            st.error(
                f"Scene {number} audio duration detection failed:\n"
                + str(error)
            )

            st.stop()

        # Keep the video slightly longer than audio.
        duration = max(
            1.0,
            duration + 0.15,
        )

        scene_durations.append(duration)

        # ====================================================
        # VISUAL VIDEO SOURCE
        # ====================================================

        visual_mode = scene["visual_mode"]
        try:
            if visual_mode == "Hybrid (Automatic Mix)":
                # Check an optional upload once. It is never used unless vision analysis approves it.
                uploaded_image_approved = False
                uploaded = scene.get("uploaded_file")
                if uploaded is not None:
                    status.write(f"### Scene {number}: Analysing uploaded image suitability...")
                    try:
                        suitable, image_reason = assess_uploaded_image(
                            uploaded_file=uploaded,
                            scene_prompt=scene["prompt"],
                            narration=scene["narration"],
                            account_id=get_app_secret("CLOUDFLARE_ACCOUNT_ID"),
                            api_token=get_app_secret("CLOUDFLARE_API_TOKEN"),
                        )
                        if suitable:
                            from image_generator import save_uploaded_image
                            save_uploaded_image(uploaded, image_path)
                            uploaded_image_approved = True
                            st.success(f"Uploaded image approved for Scene {number}: {image_reason}")
                        else:
                            st.info(f"Uploaded image rejected for Scene {number}: {image_reason}. It will not be used.")
                    except Exception as analysis_error:
                        st.warning(f"Image analysis failed; the uploaded image will be skipped. {analysis_error}")

                # Automatically mix four visual sources within each narration scene.
                # The sequence repeats for longer scenes; no per-scene choice is required.
                segment_count = max(8, int((duration + 5.99) // 6))
                segment_duration = duration / segment_count
                segment_videos = []
                hybrid_prompt = scene["prompt"].strip() + ", " + style_prompt

                for segment_index in range(segment_count):
                    segment_number = segment_index + 1
                    segment_path = os.path.join(
                        SCENES_DIR,
                        f"scene_{number:02d}_hybrid_{segment_number:02d}.mp4",
                    )
                    source_type = segment_index % 4

                    if source_type == 0:
                        status.write(f"### Scene {number}: Hybrid {segment_number}/{segment_count} — stock video...")
                        asset = cached_pixabay_search(scene["prompt"] + " cinematic footage", pixabay_api_key, "video")
                        if asset:
                            raw_path = os.path.join(SCENES_DIR, f"scene_{number:02d}_hybrid_{segment_number:02d}_stock.mp4")
                            download_stock_media(asset, raw_path)
                            loop_video_to_duration(raw_path, segment_path, segment_duration, width=width, height=height)
                            stock_attributions.append(asset)
                        else:
                            source_type = 3

                    if source_type == 1:
                        status.write(f"### Scene {number}: Hybrid {segment_number}/{segment_count} — approved upload or AI image...")
                        if uploaded_image_approved:
                            still_path = image_path
                        else:
                            still_path = os.path.join(IMAGES_DIR, f"scene_{number:02d}_hybrid_{segment_number:02d}.png")
                            generate_scene_image(
                                mode=image_mode,
                                prompt=hybrid_prompt + ", alternate cinematic composition, visual beat " + str(segment_number),
                                output_path=still_path, width=width, height=height,
                                uploaded_file=None, local_endpoint=local_endpoint,
                            )
                        create_motion_scene(
                            image_path=still_path, image_paths=[still_path],
                            output_path=segment_path, duration=segment_duration,
                            width=width, height=height, effect=choose_motion_effect(scene["prompt"], scene["narration"]),
                        )

                    elif source_type == 2:
                        status.write(f"### Scene {number}: Hybrid {segment_number}/{segment_count} — Runway AI video...")
                        raw_path = os.path.join(SCENES_DIR, f"scene_{number:02d}_hybrid_{segment_number:02d}_runway.mp4")
                        generate_runway_video(
                            prompt=hybrid_prompt + ", distinct continuous visual beat, shot " + str(segment_number),
                            output_path=raw_path, api_key=runway_api_key,
                            width=width, height=height, duration=ai_clip_duration,
                        )
                        loop_video_to_duration(raw_path, segment_path, segment_duration, width=width, height=height)

                    if source_type == 3:
                        status.write(f"### Scene {number}: Hybrid {segment_number}/{segment_count} — stock image...")
                        asset = cached_pixabay_search(scene["prompt"] + " photography", pixabay_api_key, "image")
                        if asset:
                            still_path = os.path.join(IMAGES_DIR, f"scene_{number:02d}_hybrid_{segment_number:02d}_stock.jpg")
                            download_stock_media(asset, still_path)
                            create_motion_scene(
                                image_path=still_path, image_paths=[still_path],
                                output_path=segment_path, duration=segment_duration,
                                width=width, height=height, effect=choose_motion_effect(scene["prompt"], scene["narration"]),
                            )
                            stock_attributions.append(asset)
                        else:
                            if uploaded_image_approved:
                                still_path = image_path
                            else:
                                still_path = os.path.join(IMAGES_DIR, f"scene_{number:02d}_hybrid_{segment_number:02d}_fallback.png")
                                generate_scene_image(
                                    mode=image_mode,
                                    prompt=hybrid_prompt + ", alternate visual beat " + str(segment_number),
                                    output_path=still_path, width=width, height=height,
                                    uploaded_file=None, local_endpoint=local_endpoint,
                                )
                            create_motion_scene(
                                image_path=still_path, image_paths=[still_path],
                                output_path=segment_path, duration=segment_duration,
                                width=width, height=height, effect=choose_motion_effect(scene["prompt"], scene["narration"]),
                            )

                    if not os.path.isfile(segment_path):
                        raise RuntimeError(f"Hybrid segment {segment_number} did not produce a video.")
                    segment_videos.append(segment_path)

                concatenate_videos(video_files=segment_videos, output_path=scene_video)

            elif visual_mode == "AI Video (Runway)":
                status.write(f"### Scene {number}: Generating real AI video...")
                raw_clip = os.path.join(SCENES_DIR, f"scene_{number:02d}_runway.mp4")
                generate_runway_video(
                    prompt=scene["prompt"].strip() + ", " + style_prompt,
                    output_path=raw_clip,
                    api_key=runway_api_key,
                    width=width,
                    height=height,
                    duration=ai_clip_duration,
                )
                loop_video_to_duration(
                    input_path=raw_clip,
                    output_path=scene_video,
                    duration=duration,
                    width=width,
                    height=height,
                )

            elif visual_mode == "Stock Media (Pixabay)":
                status.write(f"### Scene {number}: Searching Pixabay stock footage...")
                asset = cached_pixabay_search(scene["prompt"], pixabay_api_key, "video")
                if asset:
                    raw_clip = os.path.join(SCENES_DIR, f"scene_{number:02d}_pixabay.mp4")
                    download_stock_media(asset, raw_clip)
                    loop_video_to_duration(
                        input_path=raw_clip,
                        output_path=scene_video,
                        duration=duration,
                        width=width,
                        height=height,
                    )
                    stock_attributions.append(asset)
                else:
                    status.write(f"### Scene {number}: No stock video found; searching stock images...")
                    asset = cached_pixabay_search(scene["prompt"], pixabay_api_key, "image")
                    if not asset:
                        raise RuntimeError("Pixabay returned no matching video or image for this scene.")
                    stock_image = os.path.join(IMAGES_DIR, f"scene_{number:02d}_pixabay.jpg")
                    download_stock_media(asset, stock_image)
                    create_motion_scene(
                        image_path=stock_image,
                        image_paths=[stock_image],
                        output_path=scene_video,
                        duration=duration,
                        width=width,
                        height=height,
                        effect=choose_motion_effect(scene["prompt"], scene["narration"]),
                    )
                    stock_attributions.append(asset)

            else:
                status.write(f"### Scene {number}: Creating image-based animation...")
                create_motion_scene(
                    image_path=image_path,
                    image_paths=frame_paths,
                    output_path=scene_video,
                    duration=duration,
                    width=width,
                    height=height,
                    effect=choose_motion_effect(scene["prompt"], scene["narration"]),
                )

        except Exception as error:
            st.error(
                f"Scene {number} video creation failed:\n"
                + str(error)
            )
            st.stop()

        scene_videos.append(scene_video)

        # CAPTIONS
        # ====================================================

        if caption_enabled:

            status.write(
                f"### Scene {number}: Creating captions..."
            )

            try:

                create_scene_srt(
                    narration=scene["narration"],
                    duration=duration,
                    output_path=subtitle_path,
                )

            except Exception as error:

                st.error(
                    f"Scene {number} caption generation failed:\n"
                    + str(error)
                )

                st.stop()

            subtitle_files.append(
                subtitle_path
            )

        progress.progress(
            (index + 1) / len(scenes)
        )

    # ========================================================
    # COMBINE VIDEO
    # ========================================================

    status.write(
        "### 🎬 Combining video scenes..."
    )

    combined_video = os.path.join(
        FINAL_DIR,
        "combined_video.mp4",
    )

    try:

        concatenate_videos(
            video_files=scene_videos,
            output_path=combined_video,
        )

    except Exception as error:

        st.error(
            "Video combination failed:\n"
            + str(error)
        )

        st.stop()

    # ========================================================
    # COMBINE AUDIO
    # ========================================================

    status.write(
        "### 🎙️ Combining narration..."
    )

    combined_audio = os.path.join(
        FINAL_DIR,
        "combined_audio.mp3",
    )

    try:

        concatenate_audio(
            audio_files=audio_files,
            output_path=combined_audio,
        )

    except Exception as error:

        st.error(
            "Audio combination failed:\n"
            + str(error)
        )

        st.stop()

    # ========================================================
    # MUX AUDIO + VIDEO
    # ========================================================

    status.write(
        f"### 🔊 Adding {language} narration..."
    )

    video_with_audio = os.path.join(
        FINAL_DIR,
        "video_with_audio.mp4",
    )

    try:

        mux_audio(
            video_path=combined_video,
            audio_path=combined_audio,
            output_path=video_with_audio,
        )

    except Exception as error:

        st.error(
            "Audio/video rendering failed:\n"
            + str(error)
        )

        st.stop()

    # ========================================================
    # CAPTIONS
    # ========================================================

    final_video = video_with_audio

    if caption_enabled:

        status.write(
            "### 💬 Combining captions..."
        )

        combined_srt = os.path.join(
            FINAL_DIR,
            "captions.srt",
        )

        try:

            combine_srt_files(
                subtitle_files=subtitle_files,
                scene_durations=scene_durations,
                output_path=combined_srt,
            )

        except Exception as error:

            st.error(
                "Caption combination failed:\n"
                + str(error)
            )

            st.stop()

        status.write(
            "### 🎨 Burning captions into video..."
        )

        captioned_video = os.path.join(
            FINAL_DIR,
            "final_video.mp4",
        )

        try:

            burn_captions(
                video_path=video_with_audio,
                subtitle_path=combined_srt,
                output_path=captioned_video,
                scene_video_paths=scene_videos,
                scene_durations=scene_durations,
            )

        except Exception as error:

            st.error(
                "Caption rendering failed:\n"
                + str(error)
            )

            st.stop()

        final_video = captioned_video

    # ========================================================
    # COMPLETE
    # ========================================================

    progress.progress(1.0)

    status.success(
        "🎉 Video generation complete!"
    )

    st.balloons()

    st.subheader(
        "🎬 Final Video"
    )

    try:

        with open(
            final_video,
            "rb",
        ) as file:

            video_bytes = file.read()

    except Exception as error:

        st.error(
            "Could not read final video:\n"
            + str(error)
        )

        st.stop()

    st.video(
        video_bytes
    )

    # ========================================================
    # THUMBNAIL EXPORT
    # ========================================================

    st.subheader("🖼️ Video Thumbnail")
    thumbnail_outputs = []

    if thumbnail_mode in ("Automatic frame", "Both"):
        automatic_thumbnail = os.path.join(FINAL_DIR, "thumbnail_automatic.png")
        try:
            create_thumbnail_from_video(
                video_path=final_video,
                output_path=automatic_thumbnail,
                width=width,
                height=height,
                title=thumbnail_title,
            )
            thumbnail_outputs.append(("Automatic thumbnail", automatic_thumbnail))
        except Exception as error:
            st.warning(f"Automatic thumbnail could not be created: {error}")

    if thumbnail_mode in ("AI-generated design", "Both"):
        ai_thumbnail_source = os.path.join(FINAL_DIR, "thumbnail_ai_source.png")
        ai_thumbnail = os.path.join(FINAL_DIR, "thumbnail_ai.png")
        try:
            thumbnail_prompt = (
                (scenes[0]["prompt"].strip() or "A visually striking science explainer")
                + ", professional YouTube thumbnail composition, "
                + "one clear central subject, dramatic lighting, strong contrast, "
                + "clean uncluttered background, vivid but balanced colors, "
                + "important subject details away from the edges, no text, no letters, no watermark. "
                + style_prompt
            )
            thumbnail_image_mode = (
                image_mode
            )
            generate_scene_image(
                mode=thumbnail_image_mode,
                prompt=thumbnail_prompt,
                output_path=ai_thumbnail_source,
                width=width,
                height=height,
                uploaded_file=None,
                local_endpoint=local_endpoint,
            )
            create_thumbnail_from_image(
                image_path=ai_thumbnail_source,
                output_path=ai_thumbnail,
                width=width,
                height=height,
                title=thumbnail_title,
            )
            thumbnail_outputs.append(("AI-generated thumbnail", ai_thumbnail))
        except Exception as error:
            st.warning(
                "AI thumbnail generation failed. The video is still ready. "
                "Check the selected image provider and its credentials. "
                + str(error)
            )

    for thumbnail_label, thumbnail_path in thumbnail_outputs:
        st.markdown(f"**{thumbnail_label}**")
        with open(thumbnail_path, "rb") as thumbnail_file:
            thumbnail_bytes = thumbnail_file.read()
        st.image(thumbnail_bytes, use_container_width=True)
        st.download_button(
            label=f"⬇️ Download {thumbnail_label} (PNG)",
            data=thumbnail_bytes,
            file_name=os.path.basename(thumbnail_path),
            mime="image/png",
            key=f"download_{os.path.basename(thumbnail_path)}",
            use_container_width=True,
        )

    if not thumbnail_outputs:
        st.info(
            "No thumbnail was exported. Choose Automatic frame, or check your "
            "AI image provider settings and generate again."
        )

    if stock_attributions:
        st.subheader("Stock media attribution")
        for asset in stock_attributions:
            st.write(
                f"Pixabay contributor: {asset.get('creator', 'Unknown')} — "
                f"{asset.get('page_url', 'https://pixabay.com/')}"
            )

    st.download_button(
        label="⬇️ Download Final MP4",
        data=video_bytes,
        file_name="hinglish_ai_video.mp4",
        mime="video/mp4",
        use_container_width=True,
    )

    st.success(
        f"Your {language} video is ready ({video_style})."
)
