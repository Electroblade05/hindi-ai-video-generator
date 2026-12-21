# Video production modes

The app supports four production choices in the **Video Production Mode** selector:

- **Image Animation (Current project):** Cloudflare/local image generation or uploaded images, seven keyframes per generated scene, and FFmpeg transitions.
- **Real AI Video (Runway API):** text-to-video clips generated through Runway Dev (Kling 3.0 Standard). This is a paid API.
- **Stock Media (Pixabay):** searches Pixabay for a matching video clip; if no video is found, it searches for a photo and animates it. Pixabay source/contributor information is displayed after rendering.
- **Hybrid:** choose Image Animation, AI Video, or Stock Media separately for each scene.

## Streamlit secrets

Add keys in the Streamlit app's **Settings → Secrets** area. Never commit real API keys to GitHub.

Example format (replace the placeholders privately):

    PIXABAY_API_KEY = "your_pixabay_key"
    RUNWAYML_API_SECRET = "your_runway_dev_api_key"

Only the key for the selected mode is needed. Pixabay API use is subject to Pixabay's API limits and Content License. Search results are cached for 24 hours.

## Paid AI video warning

Runway Dev charges by generated video second. This integration uses Kling 3.0 Standard without generated audio; narration is added separately by this app. The estimate in the UI is based on the published rate of 9 credits per second and $0.01 per credit. Provider prices and account terms can change. A parent/guardian should manage paid API access and approve any use.

The app generates 5-, 10-, or 15-second AI clips and loops/trims them to match the narration length. This creates real moving AI clips per scene, not one uninterrupted AI shot for the entire video.

## Notes

- A hosted Streamlit app cannot connect to 127.0.0.1 on your phone or computer. The Remote Stable Diffusion option requires a publicly reachable API endpoint.
- Stock media is downloaded to the app server before editing. Attribution is retained and shown after the video is rendered.
- API generation has not been tested against the user's live API accounts. Add the required secret and test one scene before making a longer video.
