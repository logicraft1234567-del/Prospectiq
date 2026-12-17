# Landing page story: storyboard and prompts

Goal: a short human story that explains the product before the feature chapters. **Illustrative, fictional, and labelled as such on the page.**
No claims about results. The last shot shows her sending a message she is proud of, not a sale.

## Character (paste into EVERY prompt for consistency)
"Maya, late 30s, Black woman founder of a small design studio, shoulder-length natural curls, warm brown skin, navy sweater, small silver hoop earrings, tired but determined expression, cinematic shallow depth of field, soft natural window light, color grade: deep navy shadows with cool cyan highlights, 35mm film look."
Tip: generate ONE reference portrait first (Midjourney, GPT-image, Flux, Firefly), then use image-to-video from that portrait for each shot.
Camera: slow, smooth push-ins. No text, no logos, no screens showing real brands. 16:9, 5 to 8 seconds, no audio.

## Shots
| # | File | Caption on page | Prompt (after the character line) |
|---|---|---|---|
| 1 | story-1.mp4 | "Maya is great at what she does. Finding customers is the hard part." | Late evening in a small studio, Maya stares at a laptop showing an empty inbox, cold coffee beside her, city lights through the window. Slow push-in. |
| 2 | story-2.mp4 | "Hours go on searching, guessing and copying names into spreadsheets." | Close shot of her hands scrolling a messy spreadsheet and a browser with many tabs, she rubs her eyes, a rejected-email notification glows (no readable text). |
| 3 | story-3.mp4 | "A friend shows her a better way." | Next morning in a bright café, a friend (woman, 30s, green jacket) turns her laptop toward Maya and points at the screen, Maya leans in, curious, a small smile. |
| 4 | story-4.mp4 | "She describes her ideal customer in a minute." | Over-the-shoulder shot of Maya typing at a clean desk, calm and focused, warm light, the screen is a soft blue glow (no readable text). |
| 5 | story-5.mp4 | "It finds real companies, and shows the proof." | Maya reads her screen, eyebrows lift, she nods and highlights something with a finger, relief on her face, shallow depth of field. |
| 6 | story-6.mp4 | "She sends one message she's proud of." | Maya sits back, exhales, smiles, closes the laptop and looks out the window at sunrise, confident. |

## Making the files
1. Generate each shot, save as `tools/video/raw/story-N.mp4`.
2. Run `python tools/video/prepare_clips.py` (needs ffmpeg). It encodes for smooth scroll-scrubbing and makes the still frames.
3. Reload the landing page: a story section appears for every clip that exists. Missing clips are simply skipped.
4. To change captions, edit `STORY` in `landing/views.py`.

## Licensing
AI-generated: check each tool's commercial-use terms. Stock: Pexels and Pixabay allow commercial use without attribution, but check the page for each clip.
