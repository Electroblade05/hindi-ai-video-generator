# Video production modes

The app supports three production choices in the **Video Production Mode** selector:

- **Image Animation (Current project):** image generation or suitable uploaded images, seven keyframes per generated scene, and FFmpeg transitions.
- **Stock Media (Pixabay):** searches Pixabay for a matching video clip; if no video is found, it searches for a photo and animates it. Pixabay source/contributor information is displayed after rendering.
- **Hybrid (Automatic Mix):** automatically combines Pixabay stock video, generated image animation, and Pixabay stock images within each narration scene.

## Streamlit secrets

Add the Pixabay key in the Streamlit app's **Settings → Secrets** area. Never commit real API keys to GitHub.

    PIXABAY_API_KEY = "your_pixabay_key"

Only the key for the selected stock or hybrid mode is needed. Pixabay API use is subject to Pixabay's API limits and Content License. Search results are cached for 24 hours.

## Notes

- A hosted Streamlit app cannot connect to 127.0.0.1 on your phone or computer. The Remote Stable Diffusion option requires a publicly reachable API endpoint.
- Stock media is downloaded to the app server before editing. Attribution is retained and shown after the video is rendered.
- The app's narration is generated separately and muxed into the final video.
