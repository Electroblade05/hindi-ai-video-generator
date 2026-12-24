import os
import re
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

from tts import generate_voice, split_narration_chunks

from image_generator import generate_scene_image

from video_generator import (
    get_media_duration,
    create_motion_scene,
    create_procedural_scene,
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
    apply_channel_branding,
    append_attribution_cards,
    add_thumbnail_branding,
)

from stock_media import (search_pixabay, search_all_stock_images, search_all_stock_videos, download_stock_media)
from source_analyzer import assess_uploaded_image, create_scene_plan, split_narration_into_scenes


@st.cache_data(ttl=86400, show_spinner=False)
def cached_pixabay_search(query, api_key, media_type, exclude_ids=()):
    return search_pixabay(query, api_key, media_type, exclude_ids=exclude_ids)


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
# WORKFLOW SELECTOR
# ============================================================

workflow_mode = st.sidebar.radio(
    "NovaTrail workflow",
    ["AI Video Creator", "Clip Editor"],
    help="Create original videos for many topics, or cut footage you own or are licensed to edit."
)
if workflow_mode == "Clip Editor":
    from clip_editor import render_clip_editor
    render_clip_editor()
    st.stop()


# ============================================================
# HEADER
# ============================================================

st.title("🎬 Hinglish AI Video Generator")

st.markdown(
    """
Create videos using Hinglish or English narration and your choice of visual style.

Choose image animation, licensed stock media, or an automatic hybrid mix.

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

language = st.sidebar.selectbox("Narration Language", ["English", "Hinglish"])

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


content_category = st.sidebar.selectbox(
    "Content category",
    [
        "General / Any topic", "Science & Space", "Gaming Facts & Esports",
        "Technology & AI", "History", "Geography", "Mystery & Interesting Facts",
        "Education & Study", "Sports", "Entertainment & Pop Culture", "Lifestyle & How-to",
    ],
    help="Choose a niche to guide the visual direction. You can still cover any subject in your narration."
)
category_guidance = {
    "General / Any topic": "Adapt visuals to the exact subject and audience; do not force a science-documentary look.",
    "Science & Space": "Accurate scientific visualisation, astronomy, experiments, real-world scale and clear educational diagrams.",
    "Gaming Facts & Esports": "Game-world footage and visuals, gameplay moments, maps, esports arenas and gaming culture; do not invent game mechanics or show fake gameplay as real.",
    "Technology & AI": "Modern devices, computing hardware, robotics, software interfaces and credible technology environments.",
    "History": "Period-appropriate environments, clothing, objects and architecture; avoid anachronisms.",
    "Geography": "Accurate landscapes, maps, terrain, cities and environmental context.",
    "Mystery & Interesting Facts": "Curiosity-driven visual storytelling, intriguing but factual imagery; avoid presenting speculation as fact.",
    "Education & Study": "Clear classroom visuals, readable conceptual diagrams and practical examples.",
    "Sports": "Authentic sporting environments, equipment, tactics and athletic action; avoid fabricated statistics.",
    "Entertainment & Pop Culture": "Subject-appropriate cinematic visuals and cultural context; avoid implying fabricated events are real.",
    "Lifestyle & How-to": "Clear step-by-step visuals, tools and everyday settings appropriate to the topic.",
}


# ============================================================
# VIDEO VISUAL STYLE
# ============================================================

video_style = st.sidebar.selectbox(
    "Video Style",
    ["Cinematic", "2D Animated Explainer"],
    help="The 2D option follows the illustrated science-explainer look used in the earlier WASP-76b video.",
)


# ============================================================
# VIDEO PRODUCTION MODE
# ============================================================

if video_style == "2D Animated Explainer":
    production_mode_options = ["Image Animation (Current project)"]
    production_help = (
        "The WASP-76b-style 2D look uses generated illustrated keyframes and "
        "camera movement so stock footage does not break the visual style."
    )
else:
    production_mode_options = [
        "Image Animation (Current project)",
        "Stock Media (All Providers)",
        "Hybrid (Automatic Mix)",
    ]
    production_help = (
        "Use one unified stock-media mode for images, video clips, or an automatic mix "
        "from every configured provider. Hybrid also uses the full stock-media provider pool."
    )

production_mode = st.sidebar.selectbox(
    "Video Production Mode",
    production_mode_options,
    help=production_help,
)

stock_media_type = "Automatic mix (images + video clips)"
if production_mode == "Stock Media (All Providers)":
    stock_media_type = st.sidebar.selectbox(
        "Stock Media Type",
        [
            "Automatic mix (images + video clips)",
            "Video clips only",
            "Images only",
        ],
        help="Automatic mix alternates image and video sources across scenes, with a fallback to the other media type when a search has no result.",
    )

pixabay_api_key = get_app_secret("PIXABAY_API_KEY")
unsplash_access_key = get_app_secret("UNSPLASH_ACCESS_KEY")
pexels_api_key = get_app_secret("PEXELS_API_KEY")
coverr_api_key = get_app_secret("COVERR_API_KEY")
smithsonian_api_key = get_app_secret("SMITHSONIAN_API_KEY")
europeana_api_key = get_app_secret("EUROPEANA_API_KEY")
flickr_api_key = get_app_secret("FLICKR_API_KEY")
flickr_commercial_approved = str(get_app_secret("FLICKR_COMMERCIAL_USE_APPROVED")).lower() in ("1", "true", "yes")
google_api_key = get_app_secret("GOOGLE_CSE_API_KEY")
google_search_engine_id = get_app_secret("GOOGLE_CSE_SEARCH_ENGINE_ID")

st.sidebar.caption(
    "Google Images discovery is wired into Image Animation's stock fallback, Hybrid image segments, "
    "and Stock Media image search. It requires eligible Google Custom Search credentials; "
    "Google does not provide a reliable commercial-licence guarantee, so verify the original source."
)

if production_mode in ("Stock Media (All Providers)", "Hybrid (Automatic Mix)"):
    st.sidebar.info(
        "Video: Pixabay, Pexels, Coverr, NASA, Wikimedia Commons and Internet Archive. "
        "Images: NASA, Wikimedia Commons, Openverse, Internet Archive, Smithsonian, "
        "Europeana, Flickr, Pixabay, Unsplash and Pexels."
    )
    st.sidebar.caption(
        "Optional keys: PIXABAY_API_KEY, PEXELS_API_KEY, COVERR_API_KEY, "
        "UNSPLASH_ACCESS_KEY, SMITHSONIAN_API_KEY, EUROPEANA_API_KEY and FLICKR_API_KEY. "
        "Google Images also supports existing Programmable Search credentials: "
        "GOOGLE_CSE_API_KEY and GOOGLE_CSE_SEARCH_ENGINE_ID. "
        "NASA, Wikimedia Commons, Internet Archive and basic Openverse search need no key. "
        "Flickr stays disabled unless FLICKR_COMMERCIAL_USE_APPROVED=true. "
        "Google results are candidates only: verify the original source licence before publishing."
    )
    st.sidebar.markdown(
        "[Videos by Coverr](https://coverr.co/?utm_source=NovaTrail&utm_medium=referral&utm_campaign=api) · "
        "[Browse Mixkit](https://mixkit.co/free-stock-video/) · "
        "[Browse Videvo](https://www.videvo.net/)"
    )
    if flickr_api_key and not flickr_commercial_approved:
        st.sidebar.warning(
            "Flickr is disabled: obtain Flickr's prior permission for commercial API use, "
            "then set FLICKR_COMMERCIAL_USE_APPROVED=true. A key alone is not enough."
        )

# Keep the 2D art direction consistent by avoiding photographic stock footage.
if video_style == "2D Animated Explainer":
    st.sidebar.info(
        "2D mode is locked to Image Animation to preserve the illustrated style."
    )

if video_style == "2D Animated Explainer":
    # Match the polished illustrated science-explainer look used in the
    # earlier WASP-76b video: bold shapes, rich colour, layered backgrounds,
    # clear silhouettes and smooth camera/parallax movement.
    style_prompt = (
        "polished 2D illustrated science-explainer artwork in the same visual "
        "direction as the earlier WASP-76b explainer, crisp confident outlines, "
        "bold readable silhouettes, clean cel-shaded forms with subtle painted "
        "texture, rich saturated but balanced colours, dramatic gradients, "
        "layered parallax-ready foreground midground and background, expressive "
        "scientific environments, cinematic educational composition, consistent "
        "art direction and object design across all frames, visually clear and "
        "scientifically accurate, flat 2D illustration not photorealistic, "
        "not 3D CGI, no text, no labels, no watermark"
    )
else:
    style_prompt = (
        "cinematic realistic science documentary frame, "
        "dramatic natural lighting, detailed textures, "
        "professional film composition, no text, no watermark"
    )


# ============================================================
# NATURAL VOICE DELIVERY
# ============================================================

delivery_preset = st.sidebar.selectbox(
    "Narration Delivery",
    [
        "Natural documentary (recommended)",
        "Warm storytelling",
        "Energetic science explainer",
        "Calm cinematic",
        "Custom",
    ],
    help=(
        "These presets adjust the neural voice's pacing and pitch. "
        "They do not add artificial emotion or change the selected voice."
    ),
)

# Slightly slower pacing and a restrained lower pitch help the Hindi
# male neural voice sound steadier and clearer without making it unnaturally deep.
if voice_option == "Male (Hindi)":
    delivery_settings = {
        # Keep pitch close to the voice's natural register; excessive slowing
        # and pitch reduction can make neural narration sound synthetic.
        "Natural documentary (recommended)": ("-4%", "+0Hz"),
        "Warm storytelling": ("-6%", "-1Hz"),
        "Energetic science explainer": ("-1%", "+0Hz"),
        "Calm cinematic": ("-8%", "-1Hz"),
    }
else:
    delivery_settings = {
        "Natural documentary (recommended)": ("-5%", "+0Hz"),
        "Warm storytelling": ("-8%", "-1Hz"),
        "Energetic science explainer": ("+0%", "+1Hz"),
        "Calm cinematic": ("-12%", "-2Hz"),
    }

if delivery_preset == "Custom":
    speech_rate = st.sidebar.select_slider(
        "Speech Rate",
        options=["-15%", "-10%", "-5%", "+0%", "+5%", "+10%", "+15%"],
        value="-5%",
    )
    voice_pitch = st.sidebar.select_slider(
        "Voice Pitch",
        options=["-4Hz", "-2Hz", "+0Hz", "+2Hz", "+4Hz"],
        value="+0Hz",
    )
else:
    speech_rate, voice_pitch = delivery_settings[delivery_preset]
    st.sidebar.caption(
        f"Rate: {speech_rate} · Pitch: {voice_pitch}"
    )


# ============================================================
# CAPTIONS
# ============================================================

caption_enabled = st.sidebar.checkbox(
    "Enable captions",
    value=True,
)

# ============================================================
# NOVA TRAIL LAB X BRANDING
# ============================================================

st.sidebar.markdown("---")
st.sidebar.header("🚀 NOVA TRAIL LAB X Branding")
branding_enabled = st.sidebar.checkbox("Enable channel branding", value=True)
brand_watermark = st.sidebar.checkbox("Add video watermark", value=True, disabled=not branding_enabled)
brand_intro = st.sidebar.checkbox("Add branded opening", value=True, disabled=not branding_enabled)
brand_outro = st.sidebar.checkbox("Add branded ending", value=True, disabled=not branding_enabled)
brand_thumbnail = st.sidebar.checkbox("Brand generated thumbnails", value=True, disabled=not branding_enabled)
brand_tagline = st.sidebar.text_input(
    "Brand tagline",
    value="EXPLORE • DISCOVER • INNOVATE",
    max_chars=60,
    disabled=not branding_enabled,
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

st.sidebar.caption(
    "Cloudflare mode: Cloudflare → optional ModelScope → AI Horde community workers → optional backup Stable Diffusion → stock media. "
    "Remote mode: your Stable Diffusion endpoint → optional ModelScope → AI Horde → stock media. "
    "ModelScope needs MODELSCOPE_API_KEY and MODELSCOPE_IMAGE_MODEL in private Streamlit Secrets. "
    "AI Horde works without a key; AI_HORDE_API_KEY is optional and can improve queue priority. "
    "Anonymous AI Horde requests may wait longer because volunteer workers handle generation."
)

# ============================================================
# LOCAL IMAGE SERVER
# ============================================================

local_endpoint = ""


if image_mode == "Remote Stable Diffusion API":

    local_endpoint = st.sidebar.text_input(
        "Primary Stable Diffusion API URL",
        value="",
        placeholder="https://your-public-api.example.com",
        help="Use a publicly reachable HTTPS URL. localhost and 127.0.0.1 will not work from hosted Streamlit.",
    ).strip()

    st.sidebar.info(
        "A hosted Streamlit app cannot reach Stable Diffusion running only on your phone or PC. "
        "Expose the API securely through a public HTTPS endpoint."
    )

else:
    local_endpoint = st.sidebar.text_input(
        "Backup Stable Diffusion API URL (optional)",
        value="",
        placeholder="https://your-backup-api.example.com",
        help="Used only if Cloudflare and an enabled ModelScope API model fail. Must be publicly reachable over HTTPS.",
    ).strip()


# ============================================================
# OPTIONAL YOUTUBE SOURCE
# ============================================================

st.subheader("🔗 Optional YouTube source")
source_url = st.text_input(
    "Paste a YouTube video URL (optional)",
    placeholder="https://www.youtube.com/watch?v=...",
    help="If provided, the app analyses available source information and creates a fresh narration and visual plan. It does not download or copy the source video.",
)
source_adaptation = st.selectbox(
    "How should the new video use the source?",
    [
        "Original explainer (same topic)",
        "Scene-by-scene adaptation (new narration and visuals)",
    ],
    help="Both options create a new video. The adaptation follows broad ideas and progression, not copied dialogue or exact shots.",
)

# ============================================================
# SCENE COUNT
# ============================================================

scene_count = st.number_input(
    "Number of scenes",
    min_value=2,
    max_value=30,
    value=6,
    step=1,
    help="Choose how many separate visual prompts you want to provide.",
)


# ============================================================
# ONE CONTINUOUS NARRATION + SCENE-BY-SCENE VISUAL PROMPTS
# ============================================================

st.subheader("🎙️ Complete Narration — one audio track")
full_narration_input = st.text_area(
    narration_label,
    height=260,
    placeholder=narration_placeholder + " Add the complete narration for your video here.",
    help="Enter the full narration once. The app creates one continuous audio file for the entire video.",
)

st.subheader("🎨 Visual Prompts — one prompt per scene")
st.caption(
    "Write a separate visual prompt for every scene. Keep the same art direction and recurring subject details "
    "across prompts. The narration remains one continuous audio track."
)
scene_visual_prompts = []
for prompt_index in range(int(scene_count)):
    scene_visual_prompts.append(
        st.text_area(
            f"Scene {prompt_index + 1} — Visual Prompt",
            height=110,
            placeholder=(
                "2D illustrated science-explainer scene: describe the subject, setting, composition, "
                "lighting, camera framing and movement. Keep the established WASP-76b visual style."
                if video_style == "2D Animated Explainer"
                else "Describe this scene's subject, environment, camera angle, lighting and movement."
            ),
            key=f"scene_visual_prompt_{prompt_index + 1}",
        )
    )

scenes = []

st.subheader("🖼️ Upload Images for Automatic Scene Matching")
uploaded_scene_images = st.file_uploader(
    "Upload multiple images",
    type=["png", "jpg", "jpeg", "webp"],
    accept_multiple_files=True,
    help="Upload up to 30 images. The AI checks each image against your scene prompts and narration. Images that do not fit are skipped; AI-generated visuals are used instead.",
)
if len(uploaded_scene_images) > 30:
    st.warning("Only the first 30 uploaded images will be considered.")
    uploaded_scene_images = uploaded_scene_images[:30]
if uploaded_scene_images:
    st.caption(f"{len(uploaded_scene_images)} image(s) ready for AI scene matching.")

# ============================================================
# API VALIDATION AND COST NOTICE
# ============================================================

if production_mode in ("Stock Media (All Providers)", "Hybrid (Automatic Mix)"):
    st.caption(
        "Stock video: Pixabay, Pexels, Coverr, NASA, Wikimedia Commons and Internet Archive. "
        "Stock images: NASA, Wikimedia Commons, Openverse, Internet Archive, Smithsonian, "
        "Europeana, Flickr (only when commercial API use is approved), Pixabay, Unsplash and Pexels. "
        "Mixkit and Videvo are provided as manual browsing sources because no supported public search API was verified. "
        "Hybrid uses the same integrated stock providers. Check each asset's licence before publishing."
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

    scene_visual_mode = (
        "Hybrid (Automatic Mix)" if production_mode == "Hybrid (Automatic Mix)" else
        "Stock Media (All Providers)" if production_mode == "Stock Media (All Providers)" else
        "Image Animation"
    )

    if source_url.strip():
        try:
            st.info("Trying YouTube captions first; if unavailable, using public video metadata...")
            planned_scenes, source_video_id = create_scene_plan(
                url=source_url.strip(),
                adaptation=source_adaptation,
                language=language,
                scene_count=int(scene_count),
                account_id=get_app_secret("CLOUDFLARE_ACCOUNT_ID"),
                api_token=get_app_secret("CLOUDFLARE_API_TOKEN"),
            )
            scenes = [
                {
                    "prompt": item["prompt"],
                    "narration": item["narration"],
                    "effect": "auto",
                    "uploaded_file": None,
                    "visual_mode": scene_visual_mode,
                }
                for item in planned_scenes
            ]
            st.success(
                f"Source analysed. Created {len(scenes)} original scenes from accessible captions "
                f"for video ID {source_video_id}."
            )
            with st.expander("Review the automatically created scene plan", expanded=False):
                for scene_index, planned in enumerate(scenes, start=1):
                    st.markdown(f"**Scene {scene_index} — Visual prompt**")
                    st.write(planned["prompt"])
                    st.markdown("**New narration**")
                    st.write(planned["narration"])
        except Exception as error:
            st.error(f"YouTube source analysis failed: {error}")
            st.stop()
    else:
        if not full_narration_input.strip():
            st.error("Enter your complete narration, or provide a YouTube URL.")
            st.stop()
        missing_prompts = [
            index + 1 for index, prompt in enumerate(scene_visual_prompts)
            if not prompt.strip()
        ]
        if missing_prompts:
            st.error(
                "Add a visual prompt for every scene. Missing scene(s): "
                + ", ".join(str(number) for number in missing_prompts)
            )
            st.stop()

        try:
            narration_segments = split_narration_into_scenes(
                narration=full_narration_input.strip(),
                scene_count=int(scene_count),
            )
            if len(narration_segments) != len(scene_visual_prompts):
                raise RuntimeError("The narration could not be divided across all visual scenes.")
            scenes = [
                {
                    "prompt": prompt.strip(),
                    "narration": narration_segments[index],
                    "effect": "auto",
                    "uploaded_file": None,
                    "visual_mode": scene_visual_mode,
                }
                for index, prompt in enumerate(scene_visual_prompts)
            ]
            st.success(
                f"Created {len(scenes)} scene visuals. The full narration will be generated as one continuous audio track."
            )
            with st.expander("Review scene prompts and narration alignment", expanded=False):
                for scene_index, planned in enumerate(scenes, start=1):
                    st.markdown(f"**Scene {scene_index} — Visual prompt**")
                    st.write(planned["prompt"])
                    st.markdown("**Narration segment used for timing and captions**")
                    st.write(planned["narration"])
        except Exception as error:
            st.error(f"Scene setup failed: {error}")
            st.stop()

    # Apply the selected niche context to every scene, whether generated
    # from manual narration or an accessible YouTube transcript.
    for scene in scenes:
        scene["prompt"] = (
            scene["prompt"].strip()
            + ". Content category: " + content_category + ". Visual direction: "
            + category_guidance[content_category]
        )

    # ========================================================
    # AI IMAGE-TO-SCENE MATCHING
    # ========================================================

    available_uploads = list(uploaded_scene_images or [])
    if available_uploads:
        st.subheader("🤖 AI image suitability review")
        matching_status = st.empty()
        for scene_index, scene in enumerate(scenes):
            if not available_uploads:
                scene["uploaded_file"] = None
                scene["uploaded_image_approved"] = False
                continue

            matching_status.write(
                f"Checking uploaded images for Scene {scene_index + 1}/{len(scenes)}..."
            )
            selected_upload = None
            selected_reason = ""
            rejected_reasons = []

            for candidate in list(available_uploads):
                try:
                    suitable, reason = assess_uploaded_image(
                        uploaded_file=candidate,
                        scene_prompt=scene["prompt"],
                        narration=scene["narration"],
                        account_id=get_app_secret("CLOUDFLARE_ACCOUNT_ID"),
                        api_token=get_app_secret("CLOUDFLARE_API_TOKEN"),
                    )
                    if suitable:
                        selected_upload = candidate
                        selected_reason = reason
                        available_uploads.remove(candidate)
                        break
                    rejected_reasons.append(reason)
                except Exception as analysis_error:
                    st.warning(
                        f"Could not analyse {candidate.name}: {analysis_error}"
                    )

            if selected_upload is not None:
                scene["uploaded_file"] = selected_upload
                scene["uploaded_image_approved"] = True
                st.success(
                    f"Scene {scene_index + 1}: {selected_upload.name} — accepted. {selected_reason}"
                )
            else:
                scene["uploaded_file"] = None
                scene["uploaded_image_approved"] = False
                if rejected_reasons:
                    st.info(
                        f"Scene {scene_index + 1}: No uploaded image was suitable. "
                        "The app will generate a scene-specific image."
                    )
                else:
                    st.info(
                        f"Scene {scene_index + 1}: No image could be approved. "
                        "The app will generate a scene-specific image."
                    )
        matching_status.empty()
    else:
        for scene in scenes:
            scene["uploaded_file"] = None
            scene["uploaded_image_approved"] = False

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

        # Stock media has keyless NASA and Wikimedia sources, so API keys are
        # optional. Configured Pixabay/Pexels/Unsplash keys simply expand results.

        if (visual_mode == "Image Animation" or is_hybrid) and image_mode == "Remote Stable Diffusion API":
            if not local_endpoint:
                st.error("Enter a public HTTPS Stable Diffusion API URL, or select Cloudflare Workers AI.")
                st.stop()
            if "127.0.0.1" in local_endpoint or "localhost" in local_endpoint:
                st.error("A hosted Streamlit app cannot use localhost. Enter a publicly reachable HTTPS endpoint.")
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
    subtitle_files = []
    scene_durations = []
    stock_attributions = []
    # Track Pixabay IDs across the entire output so one asset is not reused.
    used_stock_asset_ids = set()
    cloudflare_quota_exhausted = False

    def find_stock_image_fallback(query):
        """Retry image-only stock search with shorter, topic-focused queries."""
        stop_words = {
            "vertical", "cinematic", "realistic", "photorealistic", "documentary",
            "animation", "animated", "visualisation", "visualization", "visual",
            "shot", "scene", "camera", "movement", "moving", "slowly", "smooth",
            "dramatic", "lighting", "background", "quality", "resolution", "watermark",
            "show", "shows", "revealing", "reveal", "transition", "portrait",
            "wide", "close", "up", "down", "push", "zoom", "pan", "style",
            "inspired", "scientific", "accurate", "detailed", "render", "rendered",
            "3d", "4k", "8k", "no", "text", "logo"
        }
        words = re.findall(r"[A-Za-z0-9][A-Za-z0-9'-]*", str(query or "").lower())
        topic_words = []
        for word in words:
            if word in stop_words or len(word) < 3 or word.isdigit():
                continue
            if word not in topic_words:
                topic_words.append(word)
            if len(topic_words) >= 8:
                break

        variants = []
        for candidate in (
            str(query or "").strip(),
            " ".join(topic_words),
            " ".join(topic_words[:4]),
        ):
            candidate = candidate.strip()
            if candidate and candidate.lower() not in [v.lower() for v in variants]:
                variants.append(candidate)

        errors = []
        for search_query in variants:
            try:
                asset = search_all_stock_images(
                    search_query,
                    pixabay_api_key=pixabay_api_key,
                    unsplash_access_key=unsplash_access_key,
                    pexels_api_key=pexels_api_key,
                    smithsonian_api_key=smithsonian_api_key,
                    europeana_api_key=europeana_api_key,
                    flickr_api_key=flickr_api_key,
                    flickr_commercial_approved=flickr_commercial_approved,
                    google_api_key=google_api_key,
                    google_search_engine_id=google_search_engine_id,
                    exclude_ids=tuple(sorted(used_stock_asset_ids)),
                )
                if asset:
                    return asset
            except Exception as error:
                errors.append(f"{search_query[:55]}: {error}")

        detail = " | ".join(errors[-3:]) or "Providers returned no matching image."
        raise RuntimeError(
            f"No stock image found after {len(variants)} query variants. {detail}"
        )

    def render_stock_fallback(query, output_path, clip_duration, label):
        """Search progressively simpler queries; reuse relevant assets only as a last resort."""
        search_errors = []
        excluded = tuple(sorted(used_stock_asset_ids))

        stop_words = {
            "vertical", "cinematic", "realistic", "photorealistic", "documentary",
            "animation", "animated", "animation-style", "visualisation", "visualization",
            "visual", "shot", "scene", "camera", "movement", "moving", "slowly",
            "smooth", "dramatic", "lighting", "background", "high", "quality",
            "resolution", "4k", "8k", "no", "text", "logos", "logo", "watermark",
            "show", "shows", "revealing", "reveal", "transition", "portrait",
            "wide", "close", "up", "down", "push", "zoom", "pan", "style",
            "inspired", "scientific", "accurate", "detailed", "photography",
            "footage", "image", "video", "stock", "render", "rendered",
            "3d", "cutaway", "visualization", "visualisation", "scene",
        }
        words = re.findall(r"[A-Za-z0-9][A-Za-z0-9'-]*", str(query or "").lower())
        topic_words = []
        for word in words:
            if word in stop_words or len(word) < 3 or word.isdigit():
                continue
            if word not in topic_words:
                topic_words.append(word)
            if len(topic_words) >= 10:
                break

        query_variants = []
        for candidate in (
            str(query or "").strip(),
            " ".join(topic_words),
            " ".join(topic_words[:6]),
            " ".join(topic_words[:3]),
        ):
            candidate = candidate.strip()
            if candidate and candidate.lower() not in [item.lower() for item in query_variants]:
                query_variants.append(candidate)

        # Structured fields from NovaTrail scene prompts take priority.
        fields = dict((k.upper(), v.strip()) for k, v in re.findall(
            r"(?im)^\s*(STOCK_[A-Z_]+|VISUAL)\s*:\s*([^\n]+)", str(query)))
        preferred = fields.get("STOCK_SOURCE", "").lower()
        primary = fields.get("STOCK_QUERY", "")
        fallback = fields.get("STOCK_FALLBACK_QUERY", "")
        fallback_source = fields.get("STOCK_FALLBACK_SOURCE", "").lower()
        if primary:
            query_variants = list(dict.fromkeys([q for q in (primary, fallback) if q] + query_variants[1:]))
        asset = None
        if primary:
            import stock_media as sm
            def directed(source, term):
                if "nasa" in source or "jpl" in source:
                    funcs = [sm.search_nasa_video, sm.search_nasa_image] if fields.get("STOCK_TYPE", "").lower() == "video" else [sm.search_nasa_image, sm.search_nasa_video]
                    for fn in funcs:
                        try:
                            hit = fn(term, exclude_ids=excluded)
                            if hit:
                                return hit
                        except Exception as exc:
                            search_errors.append(str(exc)[:180])
                elif "wikimedia" in source:
                    for fn in (sm.search_wikimedia_image, sm.search_wikimedia_video):
                        try:
                            hit = fn(term, exclude_ids=excluded)
                            if hit:
                                return hit
                        except Exception as exc:
                            search_errors.append(str(exc)[:180])
                elif "pexels" in source and pexels_api_key:
                    for fn in (sm.search_pexels_video, sm.search_pexels_image):
                        try:
                            hit = fn(term, pexels_api_key, exclude_ids=excluded)
                            if hit:
                                return hit
                        except Exception as exc:
                            search_errors.append(str(exc)[:180])
                elif "pixabay" in source and pixabay_api_key:
                    for kind in ("video", "image"):
                        try:
                            hit = sm.search_pixabay(term, pixabay_api_key, media_type=kind, exclude_ids=excluded)
                            if hit:
                                return hit
                        except Exception as exc:
                            search_errors.append(str(exc)[:180])
                return None
            asset = directed(preferred, primary)
            if not asset and fallback:
                asset = directed(fallback_source, fallback)
        # First prefer unused assets. If the catalogue has no fresh match,
        # retry without exclusions so a relevant clip/image can be reused.
        for allow_reuse in (False, True):
            if asset:
                break
            current_exclusions = () if allow_reuse else excluded
            for search_query in query_variants:
                for media_kind in ("image", "video"):
                    try:
                        if media_kind == "image":
                            candidate = search_all_stock_images(
                                search_query,
                                pixabay_api_key=pixabay_api_key,
                                unsplash_access_key=unsplash_access_key,
                                pexels_api_key=pexels_api_key,
                                smithsonian_api_key=smithsonian_api_key,
                                europeana_api_key=europeana_api_key,
                                flickr_api_key=flickr_api_key,
                                flickr_commercial_approved=flickr_commercial_approved,
                                google_api_key=google_api_key,
                                google_search_engine_id=google_search_engine_id,
                                exclude_ids=current_exclusions,
                            )
                        else:
                            candidate = search_all_stock_videos(
                                search_query,
                                pixabay_api_key=pixabay_api_key,
                                pexels_api_key=pexels_api_key,
                                coverr_api_key=coverr_api_key,
                                exclude_ids=current_exclusions,
                            )
                        if candidate:
                            asset = candidate
                            break
                    except Exception as error:
                        search_errors.append(
                            f"{media_kind} search ({search_query[:55]}): {str(error)[:240]}"
                        )
                if asset:
                    break
            if asset:
                break

        if not asset:
            detail = " | ".join(search_errors[-5:])
            if not detail:
                detail = "Providers returned no matching reusable assets."
            raise RuntimeError(
                f"No suitable stock media was found for {label} after "
                f"{len(query_variants)} query variants, including a reuse attempt. "
                + detail
            )

        if asset.get("id") is not None:
            used_stock_asset_ids.add(str(asset["id"]))
        stock_attributions.append(asset)

        if asset.get("media_type") == "video":
            raw_path = os.path.splitext(output_path)[0] + "_stock.mp4"
            download_stock_media(asset, raw_path)
            loop_video_to_duration(
                raw_path, output_path, clip_duration, width=width, height=height
            )
        else:
            ext = os.path.splitext(asset.get("url", "").split("?")[0])[1].lower()
            if ext not in (".jpg", ".jpeg", ".png", ".webp"):
                ext = ".jpg"
            still_path = os.path.splitext(output_path)[0] + "_stock" + ext
            download_stock_media(asset, still_path)
            create_motion_scene(
                image_path=still_path,
                image_paths=[still_path],
                output_path=output_path,
                duration=clip_duration,
                width=width,
                height=height,
                effect=choose_motion_effect(query, ""),
            )

        if not os.path.isfile(output_path) or os.path.getsize(output_path) == 0:
            raise RuntimeError(f"{label}: selected stock media did not render a video.")
        return asset

    def render_any_fallback(query, output_path, clip_duration, label):
        """Use relevant stock media when possible; otherwise render a local graphic scene."""
        try:
            return render_stock_fallback(query, output_path, clip_duration, label)
        except Exception as stock_error:
            # This fallback is fully local: it does not need an API key, quota,
            # remote image host, or external media download.
            create_procedural_scene(
                prompt=query,
                output_path=output_path,
                duration=clip_duration,
                width=width,
                height=height,
            )
            st.warning(
                f"{label}: no reusable stock asset was available. "
                "NovaTrail created a local explanatory visual instead. "
                f"Stock search details: {str(stock_error)[:350]}"
            )
            return None

    progress = st.progress(0)
    status = st.empty()

    # Generate the entire script in one Edge TTS request, producing one
    # continuous audio file instead of separate MP3 files per scene.
    full_narration = (
        full_narration_input.strip()
        if not source_url.strip()
        else "\n\n".join(
            str(scene["narration"]).strip()
            for scene in scenes
            if str(scene.get("narration", "")).strip()
        )
    )
    narration_path = os.path.join(AUDIO_DIR, "full_narration.mp3")
    status.write(f"### Creating one continuous {language} narration...")
    try:
        narration_chunks = split_narration_chunks(full_narration, max_chars=420)
        if not narration_chunks:
            raise RuntimeError("Narration is empty after text preparation.")
        chunk_audio_paths = []
        chunk_progress = status.progress(0, text="Preparing narration chunks...")
        for chunk_index, narration_chunk in enumerate(narration_chunks):
            chunk_path = os.path.join(
                AUDIO_DIR, f"full_narration_chunk_{chunk_index + 1:03d}.mp3"
            )
            generate_voice(
                text=narration_chunk,
                output_path=chunk_path,
                voice=selected_voice,
                rate=speech_rate,
                pitch=voice_pitch,
            )
            chunk_audio_paths.append(chunk_path)
            chunk_progress.progress(
                (chunk_index + 1) / len(narration_chunks),
                text=f"Generated narration chunk {chunk_index + 1}/{len(narration_chunks)}",
            )
        if len(chunk_audio_paths) == 1:
            import shutil
            shutil.copy2(chunk_audio_paths[0], narration_path)
        else:
            concatenate_audio(audio_paths=chunk_audio_paths, output_path=narration_path)
        total_narration_duration = get_media_duration(narration_path)
        if total_narration_duration <= 0:
            raise RuntimeError("Could not determine the full narration duration.")
    except Exception as error:
        st.error("Full narration generation failed: " + str(error))
        st.stop()

    # Estimate scene cut points from narration length. These affect only
    # visual/caption timing; the audio remains one continuous file.
    scene_weights = [
        max(len(str(scene.get("narration", "")).strip()), 1)
        for scene in scenes
    ]
    total_weight = sum(scene_weights) or 1
    elapsed = 0.0
    for scene_index, weight in enumerate(scene_weights):
        if scene_index == len(scene_weights) - 1:
            scene_duration = total_narration_duration - elapsed
        else:
            scene_duration = total_narration_duration * weight / total_weight
        scene_durations.append(max(scene_duration, 0.1))
        elapsed += scene_durations[-1]

    audio_files = [narration_path]

    # ========================================================
    # PROCESS EACH SCENE
    # ========================================================

    for index, scene in enumerate(scenes):

        number = index + 1
        scene_video_pre_rendered = False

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
                if uploaded is not None and scene.get("uploaded_image_approved", False):
                    from image_generator import save_uploaded_image
                    save_uploaded_image(uploaded, image_path)
                    frame_paths = [image_path]
                    use_uploaded_image = True

                if use_uploaded_image:
                    pass
                else:
                    stock_media_used = False
                    stock_search_error = None
                    # STOCK-FIRST: search both stock images and stock videos,
                    # download and render a usable result before calling AI.
                    status.write(f"### Scene {number}: Checking suitable stock media first...")
                    try:
                        render_stock_fallback(
                            scene["prompt"], scene_video, scene_durations[index],
                            f"scene {number}",
                        )
                        scene_video_pre_rendered = True
                        stock_media_used = True
                        st.success(
                            f"Scene {number}: suitable stock media found. "
                            "Skipping AI generation for this scene."
                        )
                    except Exception as stock_error:
                        stock_search_error = stock_error
                        status.info(
                            f"Scene {number}: no usable stock media found. "
                            "Now trying AI image generation and its configured backup providers."
                        )

                    if not stock_media_used:
                        frame_motion = [
                            "establishing wide view, opening composition",
                            "camera moves slightly closer, subject remains identical",
                            "subject shifts subtly to the right, same environment",
                            "new intermediate pose, preserve character and object design",
                            "camera gently moves around the same subject",
                            "subject continues the same action, consistent lighting",
                            "settling final composition, same scene and visual identity",
                        ]
                        try:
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
                        except Exception as ai_error:
                            generated_frames = [
                                path for path in frame_paths
                                if os.path.isfile(path) and os.path.getsize(path) > 0
                            ]
                            if generated_frames:
                                first_generated = generated_frames[0]
                                frame_paths = [
                                    path if os.path.isfile(path) and os.path.getsize(path) > 0
                                    else first_generated
                                    for path in frame_paths
                                ]
                                status.warning(
                                    "An AI provider failed during keyframe generation. "
                                    "Keeping the valid frames already generated."
                                )
                            else:
                                status.warning(
                                    f"Scene {number}: AI generation and its backup providers failed. "
                                    "Trying stock-media alternatives again."
                                )
                                try:
                                    # Retry the complete stock pool, including video,
                                    # after all AI image providers have failed.
                                    render_any_fallback(
                                        scene["prompt"], scene_video, scene_durations[index],
                                        f"scene {number}",
                                    )
                                    scene_video_pre_rendered = True
                                    st.success(
                                        f"Scene {number}: continuing with an available stock or local visual fallback."
                                    )
                                except Exception as final_stock_error:
                                    raise RuntimeError(
                                        f"Stock-first search failed: {stock_search_error}; "
                                        f"AI and configured AI backups failed: {ai_error}; "
                                        f"final stock-media retry failed: {final_stock_error}"
                                    ) from final_stock_error
                    if not scene_video_pre_rendered:
                        from PIL import Image
                        Image.open(frame_paths[0]).convert("RGB").save(image_path, format="PNG")
            except Exception as error:
                st.error(
                    f"Scene {number} image generation failed:\n"
                    + str(error)
                )
                st.stop()

            if os.path.isfile(image_path) and os.path.getsize(image_path) > 0:
                st.image(
                    image_path,
                    caption=f"Scene {number} image preview",
                    width="stretch",
                )

        # AUDIO TIMING
        # This scene gets an estimated visual duration. Narration is generated
        # once for the full script and is not split at scene boundaries.
        duration = scene_durations[index]

        # ====================================================
        # VISUAL VIDEO SOURCE
        # ====================================================

        visual_mode = scene["visual_mode"]
        try:
            if visual_mode == "Hybrid (Automatic Mix)":
                # Check an optional upload once. It is never used unless vision analysis approves it.
                uploaded_image_approved = bool(
                    scene.get("uploaded_file") is not None
                    and scene.get("uploaded_image_approved", False)
                )
                uploaded = scene.get("uploaded_file")
                if uploaded_image_approved:
                    from image_generator import save_uploaded_image
                    save_uploaded_image(uploaded, image_path)
                    st.success(f"Using AI-approved uploaded image for Scene {number}: {uploaded.name}")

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
                    source_type = segment_index % 3

                    if source_type == 0:
                        status.write(f"### Scene {number}: Hybrid {segment_number}/{segment_count} — stock video...")
                        try:
                            asset = search_all_stock_videos(
                                scene["prompt"] + " cinematic footage",
                                pixabay_api_key=pixabay_api_key,
                                pexels_api_key=pexels_api_key,
                                coverr_api_key=coverr_api_key,
                                exclude_ids=tuple(sorted(used_stock_asset_ids)),
                            )
                            if asset:
                                if asset.get("id") is not None:
                                    used_stock_asset_ids.add(str(asset["id"]))
                                raw_path = os.path.join(SCENES_DIR, f"scene_{number:02d}_hybrid_{segment_number:02d}_stock.mp4")
                                download_stock_media(asset, raw_path)
                                loop_video_to_duration(raw_path, segment_path, segment_duration, width=width, height=height)
                                stock_attributions.append(asset)
                            else:
                                source_type = 2
                        except Exception as stock_video_error:
                            st.info(
                                f"Hybrid segment {segment_number}: video providers returned no usable clip; "
                                "trying image sources instead."
                            )
                            source_type = 2

                    if source_type == 1:
                        status.write(f"### Scene {number}: Hybrid {segment_number}/{segment_count} — checking stock before AI...")
                        if uploaded_image_approved:
                            still_path = image_path
                            create_motion_scene(
                                image_path=still_path, image_paths=[still_path], output_path=segment_path,
                                duration=segment_duration, width=width, height=height,
                                effect=choose_motion_effect(scene["prompt"], scene["narration"]),
                            )
                        else:
                            stock_rendered = False
                            try:
                                render_stock_fallback(
                                    scene["prompt"], segment_path, segment_duration,
                                    f"scene {number}, segment {segment_number}",
                                )
                                stock_rendered = True
                            except Exception as stock_error:
                                st.info(
                                    f"No suitable stock media for Hybrid segment {segment_number}; "
                                    "trying AI generation and its backup providers."
                                )
                            if not stock_rendered:
                                still_path = os.path.join(IMAGES_DIR, f"scene_{number:02d}_hybrid_{segment_number:02d}.png")
                                try:
                                    generate_scene_image(
                                        mode=image_mode,
                                        prompt=hybrid_prompt + ", alternate cinematic composition, visual beat " + str(segment_number),
                                        output_path=still_path, width=width, height=height,
                                        uploaded_file=None, local_endpoint=local_endpoint,
                                    )
                                except Exception as image_error:
                                    cloudflare_quota_exhausted = True
                                    st.warning(
                                        "AI generation and its configured backup providers failed. "
                                        "Trying the stock-media fallback again."
                                    )
                                    render_any_fallback(
                                        scene["prompt"], segment_path, segment_duration,
                                        f"scene {number}, segment {segment_number}",
                                    )
                                else:
                                    create_motion_scene(
                                        image_path=still_path, image_paths=[still_path], output_path=segment_path,
                                        duration=segment_duration, width=width, height=height,
                                        effect=choose_motion_effect(scene["prompt"], scene["narration"]),
                                    )
                    elif source_type == 2:
                        status.write(f"### Scene {number}: Hybrid {segment_number}/{segment_count} — stock image...")
                        try:
                            asset = search_all_stock_images(
                                scene["prompt"] + " photography",
                                pixabay_api_key=pixabay_api_key,
                                unsplash_access_key=unsplash_access_key,
                                pexels_api_key=pexels_api_key,
                                smithsonian_api_key=smithsonian_api_key,
                                europeana_api_key=europeana_api_key,
                                flickr_api_key=flickr_api_key,
                                flickr_commercial_approved=flickr_commercial_approved,
                                google_api_key=google_api_key,
                                google_search_engine_id=google_search_engine_id,
                                exclude_ids=tuple(sorted(used_stock_asset_ids)),
                            )
                        except Exception as stock_image_error:
                            asset = None
                            st.info(
                                f"Hybrid segment {segment_number}: image providers failed; "
                                "trying broader stock queries."
                            )
                        if asset:
                            if asset.get("id") is not None:
                                used_stock_asset_ids.add(str(asset["id"]))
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
                                create_motion_scene(
                                    image_path=still_path, image_paths=[still_path], output_path=segment_path,
                                    duration=segment_duration, width=width, height=height,
                                    effect=choose_motion_effect(scene["prompt"], scene["narration"]),
                                )
                            elif cloudflare_quota_exhausted:
                                render_any_fallback(scene["prompt"], segment_path, segment_duration, f"scene {number}, segment {segment_number}")
                            else:
                                still_path = os.path.join(IMAGES_DIR, f"scene_{number:02d}_hybrid_{segment_number:02d}_fallback.png")
                                try:
                                    generate_scene_image(
                                        mode=image_mode,
                                        prompt=hybrid_prompt + ", alternate visual beat " + str(segment_number),
                                        output_path=still_path, width=width, height=height,
                                        uploaded_file=None, local_endpoint=local_endpoint,
                                    )
                                except Exception as image_error:
                                    cloudflare_quota_exhausted = True
                                    st.warning("AI image providers are unavailable. Switching remaining Hybrid segments to stock media.")
                                    render_any_fallback(scene["prompt"], segment_path, segment_duration, f"scene {number}, segment {segment_number}")
                                else:
                                    create_motion_scene(
                                        image_path=still_path, image_paths=[still_path], output_path=segment_path,
                                        duration=segment_duration, width=width, height=height,
                                        effect=choose_motion_effect(scene["prompt"], scene["narration"]),
                                    )

                    if not os.path.isfile(segment_path):
                        raise RuntimeError(f"Hybrid segment {segment_number} did not produce a video.")
                    segment_videos.append(segment_path)

                concatenate_videos(video_files=segment_videos, output_path=scene_video)

            elif visual_mode == "Stock Media (All Providers)":
                # One stock-media mode handles photos and video clips. In
                # automatic mode, alternate the preferred media type by scene.
                requested_type = stock_media_type
                if requested_type == "Automatic mix (images + video clips)":
                    requested_type = "Video clips only" if index % 2 == 0 else "Images only"

                def find_stock_asset(media_choice):
                    if media_choice == "Video clips only":
                        return search_all_stock_videos(
                            scene["prompt"],
                            pixabay_api_key=pixabay_api_key,
                            pexels_api_key=pexels_api_key,
                            coverr_api_key=coverr_api_key,
                            exclude_ids=tuple(sorted(used_stock_asset_ids)),
                        )
                    return search_all_stock_images(
                        scene["prompt"],
                        pixabay_api_key=pixabay_api_key,
                        unsplash_access_key=unsplash_access_key,
                        pexels_api_key=pexels_api_key,
                        smithsonian_api_key=smithsonian_api_key,
                        europeana_api_key=europeana_api_key,
                        flickr_api_key=flickr_api_key,
                        flickr_commercial_approved=flickr_commercial_approved,
                google_api_key=google_api_key,
                google_search_engine_id=google_search_engine_id,
                        exclude_ids=tuple(sorted(used_stock_asset_ids)),
                    )

                status.write(f"### Scene {number}: Searching all stock providers ({requested_type.lower()})...")
                asset = find_stock_asset(requested_type)
                if not asset:
                    alternate_type = "Images only" if requested_type == "Video clips only" else "Video clips only"
                    status.write(f"### Scene {number}: No match; trying {alternate_type.lower()}...")
                    asset = find_stock_asset(alternate_type)

                if asset:
                    if asset.get("id") is not None:
                        used_stock_asset_ids.add(str(asset["id"]))
                    stock_attributions.append(asset)
                    provider_slug = asset.get("provider", "stock").lower().replace(" ", "_")
                    if asset.get("media_type") == "video":
                        video_url_path = asset.get("url", "").split("?")[0]
                        video_ext = os.path.splitext(video_url_path)[1].lower()
                        if video_ext not in (".mp4", ".mov", ".m4v", ".webm", ".ogv", ".ogg"):
                            video_ext = ".mp4"
                        raw_clip = os.path.join(SCENES_DIR, f"scene_{number:02d}_{provider_slug}{video_ext}")
                        download_stock_media(asset, raw_clip)
                        loop_video_to_duration(
                            input_path=raw_clip,
                            output_path=scene_video,
                            duration=duration,
                            width=width,
                            height=height,
                        )
                    else:
                        image_ext = os.path.splitext(asset.get("url", "").split("?")[0])[1].lower()
                        if image_ext not in (".jpg", ".jpeg", ".png", ".webp"):
                            image_ext = ".jpg"
                        stock_image = os.path.join(IMAGES_DIR, f"scene_{number:02d}_{provider_slug}{image_ext}")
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
                else:
                    if cloudflare_quota_exhausted:
                        render_any_fallback(scene["prompt"], scene_video, duration, f"scene {number}")
                    else:
                        status.write(f"### Scene {number}: No stock result; trying AI visual fallback...")
                        fallback_path = os.path.join(IMAGES_DIR, f"scene_{number:02d}_stock_fallback.png")
                        try:
                            generate_scene_image(
                                mode=image_mode, prompt=scene["prompt"].strip() + ", " + style_prompt,
                                output_path=fallback_path, width=width, height=height,
                                uploaded_file=None, local_endpoint=local_endpoint,
                            )
                        except Exception as image_error:
                            cloudflare_quota_exhausted = True
                            st.warning("AI image providers are unavailable. Trying stock-only fallbacks for remaining scenes.")
                            render_any_fallback(scene["prompt"], scene_video, duration, f"scene {number}")
                        else:
                            create_motion_scene(
                                image_path=fallback_path, image_paths=[fallback_path], output_path=scene_video,
                                duration=duration, width=width, height=height,
                                effect=choose_motion_effect(scene["prompt"], scene["narration"]),
                            )

            else:
                if not scene_video_pre_rendered:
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

    # Use the single original Edge TTS output directly; do not concatenate MP3s.
    combined_audio = narration_path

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
    # NOVA TRAIL LAB X BRANDING
    # ========================================================

    if branding_enabled and (brand_watermark or brand_intro or brand_outro):
        status.write("### ✨ Applying NOVA TRAIL LAB X branding...")
        branded_video = os.path.join(FINAL_DIR, "novatrail_branded_video.mp4")
        try:
            apply_channel_branding(
                input_path=final_video,
                output_path=branded_video,
                brand_name="NOVA TRAIL LAB X",
                tagline=brand_tagline,
                watermark=brand_watermark,
                intro=brand_intro,
                outro=brand_outro,
            )
            final_video = branded_video
        except Exception as error:
            st.warning(
                "Video branding could not be applied. Your unbranded video is still available. "
                + str(error)
            )

    # ========================================================
    # BURN STOCK MEDIA CREDITS INTO THE VIDEO
    # ========================================================

    if stock_attributions:
        status.write("### 🧾 Adding stock-media credits to the video...")
        credited_video = os.path.join(FINAL_DIR, "final_video_with_media_credits.mp4")
        try:
            append_attribution_cards(
                input_path=final_video,
                output_path=credited_video,
                assets=stock_attributions,
                seconds_per_card=7,
            )
            final_video = credited_video
        except Exception as error:
            st.error(
                "The video could not be completed because its stock-media credits "
                "could not be embedded. Please retry rather than publishing an "
                "uncredited export. " + str(error)
            )
            st.stop()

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
            if branding_enabled and brand_thumbnail:
                add_thumbnail_branding(automatic_thumbnail, "NOVA TRAIL LAB X")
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
            if branding_enabled and brand_thumbnail:
                add_thumbnail_branding(ai_thumbnail, "NOVA TRAIL LAB X")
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
            st.markdown(
                f"- **{asset.get('provider', 'Stock provider')}** — "
                f"{asset.get('attribution', asset.get('creator', 'Contributor'))} "
                f"[Source]({asset.get('page_url', '')})"
            )
            if asset.get("licence"):
                st.caption(f"Licence: {asset.get('licence')} {asset.get('licence_url', '')}")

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
