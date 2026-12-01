This is a modded version of Edgeware++ that adds AI integration to drive TTS and a custom corruption mode that works with any pack.

If you have never used Edgeware++ [check out the main repo for Edgeware++](https://github.com/araten10/EdgewarePlusPlus) to see what its about. If you have never used local LLM's (AI) there is a [beginners guide at the bottom](#llm-guide).

## Requirements:

   Windows: 
   
    Python 3.12+
  
Linux:

    Python 3.12+
    python3-tk
    python3-venv
    mpv
    ffmpeg


## Features:

**AI integration** 
Connect to an Open-AI compatible API and have it shape your session and drive the TTS. Assign a character and have it keep you company during your session. The AI analyses all the moods in your pack so it knows exactly what kind of filth you are watching.

**3 TTS paths:**
	

 - **Edge-tts** free online API by Microsoft. **Not very good.**

 - **Pocket-tts** Fully local, runs on CPU, has great voice cloning for a
   tiny model. **RECOMMENDED**.
   
 - [**Audio.cpp**](https://github.com/0xShug0/audio.cpp) Can run almost any TTS that exists, uses an Open-AI
   compatible API. Highest quality, best models use a fair bit of
   VRAM and can be a tight fit with the LLM, some tinkering to set up
   the server. **EXCELLENT**.

**AI Corruption and levels:**
	The ai analyses the moods and plans an escalating path into debauchery, the higher the levels go the faster the popups overwhelm you and the more intense the demands. Works for any pack.
	XP bar and buttons to let the AI know when you are getting close.

**Character cards:**
	Give the AI a personality, make your own or download any Sillytavern style character card.

**Experience cards:**
	Customize the prompts for most features in a .json to make the AI act exactly how you want it to and then share it with others.

**Forced view:**
	Your AI friend really wants you to see this popup...

**Custom Captions:**
The AI writes 10 custom captions based on the mood at every level up and adding them to the packs own captions pool for that mood.

**Customize yourself:**
	Set your gender and *equipment* to let the AI know what its working with.

**2 new tabs in the config ui:** 
with lots of settings to customize the experience.

**Custom prompt injections:**
Add whatever you want to most prompts. Give the AI more details about who you are "The user is..." Or tell it how to behave, tell it to focus more on a specific fetish or If you use audio.cpp you can give it instructions for the specific tts model you are using.

**The "Fill drive" and "Replace images" options have been disabled.** 
Sorry if you liked those features.


## Installation:

Clone the repo or download the zip package from [releases](https://github.com/Smuttut/EdgewarePlusPlus-AI-Integration/releases).

	Windows:
		Use the "Edgewaresetup.bat" to create a .venv and install requirements.txt.
		
		Use config.bat to start the config window.

		Use edgeware.bat to start the actual run with your saved settings.

		Use panic.bat to close the program, all open popups and set your panic wallpaper. 
		To stop the program you can also just close the terminal.


	Linux:
		Use setup.sh to create a .venv and install requirements.txt.
		
		Use config.sh to start the config window.

		Use edgeware.sh to start the actual run with your saved settings.

		Use panic.sh to close the program, all open popups and set your panic wallpaper.
		To stop the program you can also just close the terminal.

	

## First start:

Run **config.bat/sh** and import your pack and set all the settings like normal Edgeware++. Then head to the new Ai Controller tab and connect your LLM using the Open-AI compatible API, normally looks something like this: http://127.0.0.1:8080/v1/chat/completions	**IMPORTANT:** Most features in this mod are based upon vision capabilities so **make sure you use a vision-capable model**!

Check the other settings if you want and then select your TTS and voice. Save and exit at the bottom.

Then start **edgeware.bat/sh** You can look at the terminal window to see it working, or just minimize it for immersion.

<div id="llm-guide"></div>

## LLM beginners guide for Edgeware++ -Ai-Integration:

This guide is written from a windows users perspective, I don't use Linux, but it should be pretty similar on Linux.

We will use **llama.cpp** for this mini guide, download it [here](https://github.com/ggml-org/llama.cpp/releases) Pick one for your OS, pick CUDA if you have an Nvidia GPU if you are not sure which CUDA version to pick you can just pick VULKAN, pick VULKAN if you have an AMD GPU. Unpack it to a folder of your choice.

Local AI is constantly improving and its starting to get really good even with small models. Pick a **model** and **mmproj** based on the VRAM of your GPU. Mmproj (multimodal projector) is the vision part for the model that lets it see images, you might want to **add the model name to the filename for the mmproj** so you know what model it belongs to, example:  **Gemma-4-12B-it-QAT-mmproj-F32.gguf**

 - **Potato VRAM/CPU only** [Gemma 4 E4B](https://huggingface.co/mradermacher/gemma-4-E4B-it-heretic-GGUF/blob/main/gemma-4-E4B-it-heretic.Q4_K_M.gguf) | [mmproj](https://huggingface.co/mradermacher/gemma-4-E4B-it-heretic-GGUF/blob/main/gemma-4-E4B-it-heretic.mmproj-f16.gguf) *It works but its not great.*
 - **~10+ GB VRAM**: [Gemma 4 12b](https://huggingface.co/unsloth/gemma-4-12B-it-qat-GGUF/blob/main/gemma-4-12B-it-qat-UD-Q4_K_XL.gguf) |	[mmproj](https://huggingface.co/unsloth/gemma-4-12B-it-qat-GGUF/blob/main/mmproj-F32.gguf).  *Decent.*
 
 - **~16 GB VRAM**: [Gemma 4 26b](https://huggingface.co/unsloth/gemma-4-26B-A4B-it-qat-GGUF/blob/main/gemma-4-26B-A4B-it-qat-UD-Q4_K_XL.gguf) | [mmproj](https://huggingface.co/unsloth/gemma-4-26B-A4B-it-qat-GGUF/blob/main/mmproj-BF16.gguf). | [F16 mmproj (for RDNA 2 cards)](https://huggingface.co/unsloth/gemma-4-26B-A4B-it-qat-GGUF/blob/main/mmproj-F16.gguf) *Good!*
 
 - **~24 GB VRAM**: [Gemma 4 31b](https://huggingface.co/unsloth/gemma-4-31B-it-qat-GGUF/blob/main/gemma-4-31B-it-qat-UD-Q4_K_XL.gguf) | [mmproj](https://huggingface.co/unsloth/gemma-4-31B-it-qat-GGUF/blob/main/mmproj-BF16.gguf). *Great!*

More "**b**" (billions of parameters) more better, but also bigger. It can still be worth it to run the 12b model even with more VRAM since you can use the extra room for Audio.cpp. Gemma 4 26b is a MoE model, meaning only part of it needs to be active in your VRAM so even if the model doesnt quite fit it can still be fast. There are tons of optimizations you can use to fit models but for this guide we will only use the most basic setup. You can check [CaliperBench](https://caliperbench.com/) or the weekly model thread at [reddit.com/r/sillytavernAI](https://reddit.com/r/SillyTavernAI/) for more models, just be aware that vision is important for this program and some RP finetunes don't do as well with vision. 

**Place the model and mmproj in the root folder of llama.cpp, where "llama-server.exe" is.**

Create a new text file in the same llama.cpp root folder and name it "Startserver.bat", then right click it, select edit.

Paste this but replace the model filename after **"-m"** with the filename of the model you picked and after **"--mmproj"** with the mmproj filename.

    .\llama-server.exe -m gemma-4-12B-it-qat-UD-Q4_K_XL.gguf ^
      --mmproj Gemma-4-12B-it-QAT-mmproj-F32.gguf -c 6000 ^
      -fa on -np 1 --port 8080 ^
      --image-min-tokens 560 --image-max-tokens 1120 ^
      --batch-size 1280 --ubatch-size 1280 ^
      --cache-type-k q8_0 --cache-type-v q8_0

 - **| -m**	the model filename.

 - **| --mmproj**	the mmproj filename.

 - **| -c** 6000	The maximum context length, i.e. how much text the model can process measured in tokens, it affects VRAM so don't put more than you need. with default character cards and experience cards, edgeware-AI uses ~4.5k context on the big prompts: forced view and level up. You can see in the llama.cpp terminal if you are hitting the context limit, and features will probably stop working, like level up settings and captions.
 
 - **| -fa on**	enables flash attention, makes it faster and uses slightly less VRAM.

 - **| -np 1**	Aka --parallel, makes it so only one user/prompt can be processed at one time, saves VRAM.

 - **| --port 8080**	The port we are hosting on, might want to change it if you plan to use audio.cpp since it uses the same port by default.

 - **| --image-min-tokens 560**		Makes the vision analysis more accurate, uses more vram and is slower, but its worth it. Specific values for Gemma 4 based models.

 - **| --image-max-tokens 1120** Same thing but the max value.

 - **| --batch-size 1280**	How many tokens per batch, needs to be larger than **--image-max-tokens.** Increases VRAM a fair bit.

 - **| --ubatch-size 1280**	Same thing.

 - **| --cache-type-k q8_0**	Compresses the context cache, saves VRAM.

 - **| --cache-type-v q8_0**	Same thing.

If you are very tight on VRAM you can try removing these: **| --image-min-tokens 560 --image-max-tokens 1120 --batch-size 1280 --ubatch-size 1280 |**	Just keep an eye out for the model messing up the anatomy/clothing/anything when the model shows you an image.

**Save the Startserver.bat**

Then **run the Startserver.bat.** The terminal should show the address its running on near the bottom, its probably this: http://127.0.0.1:8080	You can open that address in the web browser if you just want to talk to the LLM (like chatgpt) for Edgeware-AI we need to **add "/v1/chat/completions"** to the end of it so it becomes "http://127.0.0.1:8080/v1/chat/completions" then you add that to the "AI Controller" tab in the config ui for Edgeware++ and you are done.

