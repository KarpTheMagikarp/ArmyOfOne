// Fabula-Lous Shader's grade, tuned for FFXIII: contrast, vibrance, local contrast
// and a soft glow. The game draws its brightest places near white already (Orphan's
// Cradle, the haze over Nautilus Park), and a plain S-curve lifts that end further
// still. This keeps the S-curve under mid-grey, brings the bright end down a touch
// instead, and never lets vibrance push a channel past white or black. The S-curve
// and the vibrance rule are CeeJay.dk's, from SweetFX's Curves and Vibrance (MIT,
// LICENSE-SweetFX.txt).
//
// Every game gets local contrast, so stone, crystal and cloth read as having depth,
// and a glow off the brightest light, both off a quarter and an eighth size copy of
// the frame. The first version left them to LR and kept XIII and XIII-2 one gentle
// pass, and next to the game's own launcher settings that read as no change at all.
//
// XIII-2's preset sets FABULA_HAZE as well. XIII-2 lays a grey veil over its sunlit
// places (the desert at dusk, New Bodhum, Academia's streets) that a fixed curve
// can't take off without crushing its dark rooms, which have none, so the frame's
// darkest level is measured every frame and only a veil that's there comes off.
//
// LR's preset sets FABULA_LIFT. LR runs a clock, and its frames go from night lit by
// lamps to a desert at noon, so nothing about its grade is fixed: each frame is read
// off a quarter size copy of itself. A frame whose brightest region sits under white
// (night, dusk, a lamplit street) has its top stretched up to it with a soft shoulder;
// one already there (Dead Dunes by day) isn't pushed past it. A lit frame's haze comes
// off the way XIII-2's does, and night keeps the look LR gave it. Then what a modern
// renderer gives a frame and LR's doesn't: local contrast, so stone and cloth read as
// having depth, and a soft glow off the light in a dark frame. All of it comes off a
// quarter and an eighth size copy of the frame, a fraction of a millisecond at 4K.
//
// LR has two looks, one for lit places and one for dark ones, blended by how lit the
// settled frame is. A street by day takes AgX's Punchy look, more exposure and a
// vignette, which takes the engine's grey veil off; a corridor keeps the mood it was
// drawn with and mostly gets its lamps glowing. Both are shown through AgX the way
// XIII is, in a pass of their own after the grade, so neither pass comes near what a
// D3D9 pixel shader can hold.

#ifndef FABULA_HAZE
	#define FABULA_HAZE 0
#endif
#ifndef FABULA_LIFT
	#define FABULA_LIFT 0
#endif

// each game's look is its preset's, so Reset in ReShade's menu lands on it
#if FABULA_HAZE
	#define FABULA_CONTRAST 0.30
	#define FABULA_HIGHLIGHTS 0.02
	#define FABULA_VIBRANCE 0.21
	#define FABULA_CLARITY 0.25
	#define FABULA_GLOW 0.16
	#define FABULA_BLOOM 0.50
	#define FABULA_WARMTH 0.055
	#define FABULA_EXPOSURE 0.3
	#define FABULA_LIT
#else
	#if FABULA_LIFT
		// the lit look. The dark one's are on its own sliders further down
		#define FABULA_CONTRAST 0.15
		#define FABULA_HIGHLIGHTS 0.02
		#define FABULA_VIBRANCE 0.30
		#define FABULA_CLARITY 0.30
		#define FABULA_GLOW 0.32
		#define FABULA_BLOOM 0.45
		#define FABULA_WARMTH 0.05
		#define FABULA_EXPOSURE 0.5
		#define FABULA_LIT ui_category = "Lit places";
	#else
		#define FABULA_CONTRAST 0.30
		#define FABULA_HIGHLIGHTS 0.05
		#define FABULA_VIBRANCE 0.21
		#define FABULA_CLARITY 0.30
		#define FABULA_GLOW 0.16
		#define FABULA_BLOOM 0.50
		#define FABULA_WARMTH 0.055
		#define FABULA_EXPOSURE 0.3
		#define FABULA_LIT
	#endif
#endif

#include "ReShadeUI.fxh"

uniform float Contrast < __UNIFORM_SLIDER_FLOAT1
	ui_min = 0.0; ui_max = 0.5;
	ui_tooltip = "The S-curve on luma, the smoothstep SweetFX's Curves runs: deeper shadows, steeper mids.";
> = FABULA_CONTRAST;

uniform float Highlights < __UNIFORM_SLIDER_FLOAT1
	ui_min = 0.0; ui_max = 0.1;
	ui_tooltip = "How much comes off the bright end at most, around 86% brightness, on top of the S-curve. White stays white.";
> = FABULA_HIGHLIGHTS;

uniform float Vibrance < __UNIFORM_SLIDER_FLOAT1 FABULA_LIT
	ui_min = 0.0; ui_max = 1.0;
	ui_tooltip = "Saturates dull colours more than vivid ones, easing off toward white and black and never pushing past either.";
> = FABULA_VIBRANCE;

uniform float Clarity < __UNIFORM_SLIDER_FLOAT1 FABULA_LIT
	ui_min = 0.0; ui_max = 1.0;
	ui_tooltip = "Local contrast: the detail against a blur of the frame around it, strongest in the mids. Hard edges are held back so nothing halos.";
> = FABULA_CLARITY;

uniform float Glow < __UNIFORM_SLIDER_FLOAT1 FABULA_LIT
	ui_min = 0.0; ui_max = 1.0;
	ui_tooltip = "A soft glow off the brightest light, screened on so it never clips anything that wasn't already white. In LR it's a night thing, gone by day, when the light is everywhere.";
> = FABULA_GLOW;

uniform float Bloom < __UNIFORM_SLIDER_FLOAT1
	ui_min = 0.0; ui_max = 1.0;
	ui_label = "Bloom width";
	ui_tooltip = "How far the glow spreads: a tight halo at 0, a wide soft haze around the light at 1.";
> = FABULA_BLOOM;

uniform float Warmth < __UNIFORM_SLIDER_FLOAT1 FABULA_LIT
	ui_min = 0.0; ui_max = 0.2;
	ui_tooltip = "Gold in the light and blue in the shade, the way a low sun paints a scene. Brightness stays where it was, and black and white stay neutral.";
> = FABULA_WARMTH;

// the frame at a quarter, blurred there, its bright part at an eighth, and that
// again at a sixteenth for the wide bloom. Each blur's halves ping-pong through a
// Soft texture, so six textures hold nine passes
texture FabulaQuarterTex { Width = BUFFER_WIDTH / 4; Height = BUFFER_HEIGHT / 4; Format = RGBA16F; };
texture FabulaSoftTex { Width = BUFFER_WIDTH / 4; Height = BUFFER_HEIGHT / 4; Format = RGBA16F; };
texture FabulaGlowTex { Width = BUFFER_WIDTH / 8; Height = BUFFER_HEIGHT / 8; Format = RGBA16F; };
texture FabulaGlowSoftTex { Width = BUFFER_WIDTH / 8; Height = BUFFER_HEIGHT / 8; Format = RGBA16F; };
sampler FabulaQuarter { Texture = FabulaQuarterTex; };
sampler FabulaSoft { Texture = FabulaSoftTex; };
sampler FabulaGlow { Texture = FabulaGlowTex; };
texture FabulaWideTex { Width = BUFFER_WIDTH / 16; Height = BUFFER_HEIGHT / 16; Format = RGBA16F; };
texture FabulaWideSoftTex { Width = BUFFER_WIDTH / 16; Height = BUFFER_HEIGHT / 16; Format = RGBA16F; };
sampler FabulaGlowSoft { Texture = FabulaGlowSoftTex; };
sampler FabulaWide { Texture = FabulaWideTex; };
sampler FabulaWideSoft { Texture = FabulaWideSoftTex; };

#if FABULA_LIFT
uniform float Whites < __UNIFORM_SLIDER_FLOAT1
	ui_min = 0.0; ui_max = 0.25;
	ui_tooltip = "The furthest under white a frame's brightest region can sit and still be stretched up to it. Read every frame, so a bright day already at white isn't pushed past it. A soft shoulder from 85% keeps a sky's gradient. Kept small so a lamp at night stays a lamp and the shadows around it stay shadows.";
> = 0.05;

uniform float Blacks < __UNIFORM_SLIDER_FLOAT1
	ui_min = 0.0; ui_max = 0.08;
	ui_tooltip = "How far the shadows come down toward black, eased in so nothing under them crushes. Off by default: LR's night and shade are already as dark as they read well.";
> = 0.0;

uniform float Hud < __UNIFORM_SLIDER_FLOAT1
	ui_min = 0.0; ui_max = 1.0;
	ui_label = "HUD backdrop";
	ui_tooltip = "How much of Clarity's added detail and the vignette are kept off the field HUD, the gauge bottom left and the map top right, so it reads as clearly as the game drew it. Only at 16:9, where LR puts them.";
> = 1.0;

// what the frame is, off the blurred quarter: per 32x18 cell its mean luma and
// darkest channel, then the frame's veil, brightest cell, mean and how much of
// the middle of it is black this frame, the first three settled, and settled a
// frame ago. Float for the same reason XIII-2's level is
texture FabulaCellTex { Width = 32; Height = 18; Format = RGBA16F; };
texture FabulaReadTex { Width = 1; Height = 1; Format = RGBA32F; };
texture FabulaSettledTex { Width = 1; Height = 1; Format = RGBA32F; };
texture FabulaKeptTex { Width = 1; Height = 1; Format = RGBA32F; };
sampler FabulaCell { Texture = FabulaCellTex; MinFilter = POINT; MagFilter = POINT; MipFilter = POINT; };
sampler FabulaRead { Texture = FabulaReadTex; MinFilter = POINT; MagFilter = POINT; MipFilter = POINT; };
sampler FabulaSettled { Texture = FabulaSettledTex; MinFilter = POINT; MagFilter = POINT; MipFilter = POINT; };
sampler FabulaKept { Texture = FabulaKeptTex; MinFilter = POINT; MagFilter = POINT; MipFilter = POINT; };
#endif

uniform bool Filmic <
	ui_label = "Filmic (AgX)";
	ui_tooltip = "The game hands over a frame it already tone mapped and clipped. This runs it back through AgX to light, adds Exposure and the glow there as light, and shows it through AgX again, so bright things roll off toward white instead of clipping. With nothing added the frame comes back as it went in.";
> = true;

uniform float Exposure < __UNIFORM_SLIDER_FLOAT1 FABULA_LIT
	ui_min = -0.5; ui_max = 1.0;
	ui_tooltip = "In stops, with Filmic on. Brighter, and AgX rolls the top off instead of clipping it.";
> = FABULA_EXPOSURE;

// AgX's curve read backwards, display to its log, one texel a step. Float, since
// the far end of it is steep and half precision would band the sky
texture FabulaAgxTex { Width = 256; Height = 1; Format = R32F; };
sampler FabulaAgx { Texture = FabulaAgxTex; AddressU = CLAMP; };

#if FABULA_LIFT
uniform float Punch < __UNIFORM_SLIDER_FLOAT1 FABULA_LIT
	ui_min = 0.0; ui_max = 1.0;
	ui_tooltip = "With Filmic on: AgX's Punchy look, denser mids for the depth a modern renderer gives a frame. Exposure keeps that from reading as a darker frame.";
> = 0.45;

uniform float PunchColour < __UNIFORM_SLIDER_FLOAT1 FABULA_LIT
	ui_min = 0.0; ui_max = 1.0;
	ui_label = "Punch colour";
	ui_tooltip = "How much richer Punch makes the colour. Low keeps LR's own palette, Luxerion's grey and Yusnaan's gold.";
> = 0.4;

uniform float Vignette < __UNIFORM_SLIDER_FLOAT1 FABULA_LIT
	ui_min = 0.0; ui_max = 0.6;
	ui_tooltip = "Darker toward the corners, so the eye goes to the middle. Never over the HUD.";
> = 0.3;

// the dark look, the same sliders again. Anything not here is the lit look's too
uniform float DarkVibrance < __UNIFORM_SLIDER_FLOAT1
	ui_category = "Dark places"; ui_label = "Vibrance";
	ui_min = 0.0; ui_max = 1.0;
	ui_tooltip = "Vibrance in a dark place: a corridor, a torchlit room, a street at dusk.";
> = 0.12;

uniform float DarkClarity < __UNIFORM_SLIDER_FLOAT1
	ui_category = "Dark places"; ui_label = "Clarity";
	ui_min = 0.0; ui_max = 1.0;
	ui_tooltip = "Clarity in a dark place.";
> = 0.30;

uniform float DarkGlow < __UNIFORM_SLIDER_FLOAT1
	ui_category = "Dark places"; ui_label = "Glow";
	ui_min = 0.0; ui_max = 1.0;
	ui_tooltip = "Glow in a dark place, off its lamps and torches, which is most of what it has to show.";
> = 0.18;

uniform float DarkWarmth < __UNIFORM_SLIDER_FLOAT1
	ui_category = "Dark places"; ui_label = "Warmth";
	ui_min = 0.0; ui_max = 0.2;
	ui_tooltip = "Warmth in a dark place. Off, since torchlight is warm already.";
> = 0.0;

uniform float DarkExposure < __UNIFORM_SLIDER_FLOAT1
	ui_category = "Dark places"; ui_label = "Exposure";
	ui_min = -0.5; ui_max = 1.0;
	ui_tooltip = "Exposure in a dark place, in stops, with Filmic on.";
> = 0.2;

uniform float DarkPunch < __UNIFORM_SLIDER_FLOAT1
	ui_category = "Dark places"; ui_label = "Punch";
	ui_min = 0.0; ui_max = 1.0;
	ui_tooltip = "Punch in a dark place. Kept low: denser mids there are just a darker room.";
> = 0.3;

uniform float DarkPunchColour < __UNIFORM_SLIDER_FLOAT1
	ui_category = "Dark places"; ui_label = "Punch colour";
	ui_min = 0.0; ui_max = 1.0;
	ui_tooltip = "Punch colour in a dark place.";
> = 0.3;

uniform float DarkVignette < __UNIFORM_SLIDER_FLOAT1
	ui_category = "Dark places"; ui_label = "Vignette";
	ui_min = 0.0; ui_max = 0.6;
	ui_tooltip = "Vignette in a dark place.";
> = 0.15;
#endif

#if FABULA_HAZE
	#define FABULA_HAZE_AMOUNT 0.45
#else
	// LR's veil is its mist, and taking it off by day crushed Luxerion's shade and
	// pulled its far streets forward, so the slider's there but starts at nothing
	#define FABULA_HAZE_AMOUNT 0.0
#endif

#if FABULA_HAZE || FABULA_LIFT
uniform float Haze < __UNIFORM_SLIDER_FLOAT1
	ui_min = 0.0; ui_max = 0.6;
	ui_tooltip = "How much of a hazy frame's grey veil comes off. It's measured every frame, so dark and clear places keep their look: they have none to take.";
> = FABULA_HAZE_AMOUNT;

uniform float FrameTime < source = "frametime"; >;
#endif

#if FABULA_HAZE

// the frame's darkest channel a 20px patch at a time, those averaged on a 32x18
// grid, the brightest cell in each of its rows and columns, then the grid's level
// this frame, settled, and settled a frame ago. Float, since the settling creeps
// up on its target in steps finer than half precision has near 0.3
texture FabulaDarkTex { Width = 128; Height = 72; Format = R16F; };
texture FabulaGridTex { Width = 32; Height = 18; Format = R16F; };
texture FabulaRowsTex { Width = 1; Height = 18; Format = R16F; };
texture FabulaColsTex { Width = 32; Height = 1; Format = R16F; };
texture FabulaNowTex { Width = 1; Height = 1; Format = R32F; };
texture FabulaLevelTex { Width = 1; Height = 1; Format = R32F; };
texture FabulaLastTex { Width = 1; Height = 1; Format = R32F; };
// how much of the grid is near white, and how much is plain black, for the glow
texture FabulaFlatTex { Width = 1; Height = 1; Format = RG16F; };
sampler FabulaDark { Texture = FabulaDarkTex; MinFilter = POINT; MagFilter = POINT; MipFilter = POINT; };
sampler FabulaGrid { Texture = FabulaGridTex; MinFilter = POINT; MagFilter = POINT; MipFilter = POINT; };
sampler FabulaRows { Texture = FabulaRowsTex; MinFilter = POINT; MagFilter = POINT; MipFilter = POINT; };
sampler FabulaCols { Texture = FabulaColsTex; MinFilter = POINT; MagFilter = POINT; MipFilter = POINT; };
sampler FabulaNow { Texture = FabulaNowTex; MinFilter = POINT; MagFilter = POINT; MipFilter = POINT; };
sampler FabulaLevel { Texture = FabulaLevelTex; MinFilter = POINT; MagFilter = POINT; MipFilter = POINT; };
sampler FabulaLast { Texture = FabulaLastTex; MinFilter = POINT; MagFilter = POINT; MipFilter = POINT; };
sampler FabulaFlat { Texture = FabulaFlatTex; MinFilter = POINT; MagFilter = POINT; MipFilter = POINT; };
#endif

#include "ReShade.fxh"

#if FABULA_HAZE
float FabulaDarkPass(float4 position : SV_Position, float2 texcoord : TexCoord) : SV_Target
{
	// 16 points across the patch, each half a pixel off so the fetch blends the
	// pixels around it rather than landing on one
	const float2 patch = float2(1.0 / 128.0, 1.0 / 72.0);
	float2 origin = texcoord - patch * 0.5 + BUFFER_PIXEL_SIZE * 0.5;
	float low = 1.0;
	[unroll] for (int y = 0; y < 4; y++)
	{
		[unroll] for (int x = 0; x < 4; x++)
		{
			float3 c = tex2Dlod(ReShade::BackBuffer, float4(origin + patch * (float2(x, y) + 0.5) * 0.25, 0.0, 0.0)).rgb;
			low = min(low, min(c.r, min(c.g, c.b)));
		}
	}
	return low;
}

float FabulaGridPass(float4 position : SV_Position, float2 texcoord : TexCoord) : SV_Target
{
	float sum = 0.0;
	[unroll] for (int y = 0; y < 4; y++)
	{
		[unroll] for (int x = 0; x < 4; x++)
			sum += tex2Dlod(FabulaDark, float4(texcoord + (float2(x, y) - 1.5) / float2(128.0, 72.0), 0.0, 0.0)).r;
	}
	return sum / 16.0;
}

float FabulaRowsPass(float4 position : SV_Position, float2 texcoord : TexCoord) : SV_Target
{
	float top = 0.0;
	[loop] for (int x = 0; x < 32; x++)
		top = max(top, tex2Dlod(FabulaGrid, float4((x + 0.5) / 32.0, texcoord.y, 0.0, 0.0)).r);
	return top;
}

float FabulaColsPass(float4 position : SV_Position, float2 texcoord : TexCoord) : SV_Target
{
	float top = 0.0;
	[loop] for (int y = 0; y < 18; y++)
		top = max(top, tex2Dlod(FabulaGrid, float4(texcoord.x, (y + 0.5) / 18.0, 0.0, 0.0)).r);
	return top;
}

float FabulaNowPass(float4 position : SV_Position, float2 texcoord : TexCoord) : SV_Target
{
	// a film's bars, or a 16:10 screen's, are black right across: the rows and
	// columns from each edge in to the first that isn't are left out, so bars
	// can't pull a hazy frame under the line on their own
	float2 low = float2(32.0, 18.0);
	float2 high = float2(-1.0, -1.0);
	[loop] for (int y = 0; y < 18; y++)
	{
		if (tex2Dlod(FabulaRows, float4(0.5, (y + 0.5) / 18.0, 0.0, 0.0)).r > 1.0 / 255.0)
		{
			low.y = min(low.y, y);
			high.y = max(high.y, y);
		}
	}
	[loop] for (int x = 0; x < 32; x++)
	{
		if (tex2Dlod(FabulaCols, float4((x + 0.5) / 32.0, 0.5, 0.0, 0.0)).r > 1.0 / 255.0)
		{
			low.x = min(low.x, x);
			high.x = max(high.x, x);
		}
	}
	// and the row or column a bar's edge cuts through, half bar and half picture,
	// so where the edge lands doesn't move the level
	low.x += low.x > 0.0 ? 1.0 : 0.0;
	low.y += low.y > 0.0 ? 1.0 : 0.0;
	high.x -= high.x < 31.0 ? 1.0 : 0.0;
	high.y -= high.y < 17.0 ? 1.0 : 0.0;

	// a harmonic mean of what's left leans on the darker cells, and the 0.05 keeps
	// one black corner, the HUD's or a black object's, from deciding it alone
	float sum = 0.0;
	float cells = 0.0;
	[loop] for (int y = 0; y < 18; y++)
	{
		[loop] for (int x = 0; x < 32; x++)
		{
			float g = tex2Dlod(FabulaGrid, float4((float2(x, y) + 0.5) / float2(32.0, 18.0), 0.0, 0.0)).r;
			float inside = x >= low.x && x <= high.x && y >= low.y && y <= high.y ? 1.0 : 0.0;
			sum += inside / (g + 0.05);
			cells += inside;
		}
	}
	return cells > 0.0 ? saturate(cells / sum - 0.05) : 0.0;
}

float FabulaLevelPass(float4 position : SV_Position, float2 texcoord : TexCoord) : SV_Target
{
	float now = tex2Dlod(FabulaNow, float4(0.5, 0.5, 0.0, 0.0)).r;
	float last = tex2Dlod(FabulaLast, float4(0.5, 0.5, 0.0, 0.0)).r;
	last = last >= 0.0 && last <= 1.0 ? last : 0.0;

	// up slowly, so a fade in from black or a flash doesn't pump the frame, down
	// quicker. By time rather than frames, with a hitch taken as a tenth of a
	// second at most, since frametime is the frame before's
	float settle = now < last ? 150.0 : 400.0;
	return lerp(last, now, 1.0 - exp(-clamp(FrameTime, 0.0, 100.0) / settle));
}

float FabulaKeepPass(float4 position : SV_Position, float2 texcoord : TexCoord) : SV_Target
{
	return tex2Dlod(FabulaLevel, float4(0.5, 0.5, 0.0, 0.0)).r;
}

// the share of cells whose darkest channel is near white, and the share at true
// black off the middle twelve rows, so a cutscene's bars don't count. The title
// and a fade through white sit around 0.6 to 0.7 white, the save menu around 0.7
// black. A field frame is near 0 on both: even a pale sky has a channel well under
// 0.7, and even a night street is lit a little almost everywhere
float2 FabulaFlatPass(float4 position : SV_Position, float2 texcoord : TexCoord) : SV_Target
{
	float white = 0.0;
	float black = 0.0;
	[loop] for (int y = 0; y < 18; y++)
	{
		[loop] for (int x = 0; x < 32; x++)
		{
			float g = tex2Dlod(FabulaGrid, float4((float2(x, y) + 0.5) / float2(32.0, 18.0), 0.0, 0.0)).r;
			white += step(0.7, g);
			black += step(g, 0.02) * (y >= 3 && y < 15 ? 1.0 : 0.0);
		}
	}
	return float2(white / 576.0, black / 384.0);
}
#endif

float4 FabulaQuarterPass(float4 position : SV_Position, float2 texcoord : TexCoord) : SV_Target
{
	// four bilinear taps a pixel off the 4x4 block's centre, each the mean of 2x2,
	// so every pixel counts once and a thin bright edge can't shimmer as it moves.
	// Spelled out, since D3D9's shader model has no integer bit ops to pick corners with
	float3 c = tex2D(ReShade::BackBuffer, texcoord + BUFFER_PIXEL_SIZE * float2(-1.0, -1.0)).rgb
	         + tex2D(ReShade::BackBuffer, texcoord + BUFFER_PIXEL_SIZE * float2(1.0, -1.0)).rgb
	         + tex2D(ReShade::BackBuffer, texcoord + BUFFER_PIXEL_SIZE * float2(-1.0, 1.0)).rgb
	         + tex2D(ReShade::BackBuffer, texcoord + BUFFER_PIXEL_SIZE * float2(1.0, 1.0)).rgb;
	c *= 0.25;
	return float4(c, dot(c, float3(0.2126, 0.7152, 0.0722)));
}

// a gaussian in six fetches a side instead of eleven, two texels a fetch: the
// bilinear filter blends each pair, so the tap sits where their weights balance
float4 Blur(sampler source, float2 texcoord, float2 step, float sigma)
{
	float4 sum = tex2D(source, texcoord);
	float total = 1.0;
	[unroll] for (int k = 1; k <= 5; k++)
	{
		float a = exp(-(2 * k - 1) * (2 * k - 1) / (2.0 * sigma * sigma));
		float b = exp(-(2 * k) * (2 * k) / (2.0 * sigma * sigma));
		float2 offset = step * ((2 * k - 1) * a + 2 * k * b) / (a + b);
		sum += (tex2D(source, texcoord + offset) + tex2D(source, texcoord - offset)) * (a + b);
		total += 2.0 * (a + b);
	}
	return sum / total;
}

// the same, ten fetches a side, for a sigma too wide for six to reach three of
float4 BlurWide(sampler source, float2 texcoord, float2 step, float sigma)
{
	float4 sum = tex2D(source, texcoord);
	float total = 1.0;
	[unroll] for (int k = 1; k <= 9; k++)
	{
		float a = exp(-(2 * k - 1) * (2 * k - 1) / (2.0 * sigma * sigma));
		float b = exp(-(2 * k) * (2 * k) / (2.0 * sigma * sigma));
		float2 offset = step * ((2 * k - 1) * a + 2 * k * b) / (a + b);
		sum += (tex2D(source, texcoord + offset) + tex2D(source, texcoord - offset)) * (a + b);
		total += 2.0 * (a + b);
	}
	return sum / total;
}

float4 FabulaAcrossPass(float4 position : SV_Position, float2 texcoord : TexCoord) : SV_Target
{
	return Blur(FabulaQuarter, texcoord, float2(4.0 * BUFFER_RCP_WIDTH, 0.0), 3.0);
}

float4 FabulaDownPass(float4 position : SV_Position, float2 texcoord : TexCoord) : SV_Target
{
	return Blur(FabulaSoft, texcoord, float2(0.0, 4.0 * BUFFER_RCP_HEIGHT), 3.0);
}

// AgX, Troy Sobotka's, in the minimal fit most shaders run: into its working
// space, a log from 12.5 stops under mid grey to 6.5 over, its contrast curve,
// and back out
static const float AgxLow = -12.47393;
static const float AgxHigh = 4.026069;

float3 AgxIn(float3 c)
{
	return float3(dot(c, float3(0.842479062253094, 0.0784335999999992, 0.0792237451477643)),
	              dot(c, float3(0.0423282422610123, 0.878468636469772, 0.0791661274605434)),
	              dot(c, float3(0.0423756549057051, 0.0784336, 0.879142973793104)));
}

float3 AgxOut(float3 c)
{
	return float3(dot(c, float3(1.19687900512, -0.09802088114, -0.09902974408)),
	              dot(c, float3(-0.052896851757, 1.151903129904, -0.098961176845)),
	              dot(c, float3(-0.052971635514, -0.098043450117, 1.151073672641)));
}

float3 AgxCurve(float3 x)
{
	float3 x2 = x * x;
	float3 x4 = x2 * x2;
	return 15.5 * x4 * x2 - 40.14 * x4 * x + 31.96 * x4 - 6.868 * x2 * x + 0.4298 * x2 + 0.1191 * x - 0.00232;
}

// the curve at 0 and 1, which bound what it can give back
static const float AgxFloor = -0.00232;
static const float AgxTop = 0.99858;

float3 AgxShow(float3 light)
{
	float3 l = (clamp(log2(max(AgxIn(light), 1e-10)), AgxLow, AgxHigh) - AgxLow) / (AgxHigh - AgxLow);
	return AgxOut(AgxCurve(l));
}

#if FABULA_LIFT
// AgX's Punchy look pulled in two: a power on the curve's output for denser mids,
// and its saturation on its own, so the depth can go up without the colour following
float3 AgxPunch(float3 light, float punch, float colour)
{
	float3 l = (clamp(log2(max(AgxIn(light), 1e-10)), AgxLow, AgxHigh) - AgxLow) / (AgxHigh - AgxLow);
	float3 shown = AgxCurve(l);
	float grey = dot(shown, float3(0.2126, 0.7152, 0.0722));
	shown = grey + (1.0 + 0.4 * colour) * (pow(max(shown, 0.0), 1.0 + 0.35 * punch) - grey);
	return AgxOut(shown);
}
#endif

float AgxBack(float s)
{
	float u = saturate((s - AgxFloor) / (AgxTop - AgxFloor));
	return tex2Dlod(FabulaAgx, float4((u * 255.0 + 0.5) / 256.0, 0.5, 0.0, 0.0)).r;
}

// what a display value was as light, the inverse of AgxShow to within half a level
float3 AgxLight(float3 shown)
{
	float3 s = AgxIn(shown);
	float3 l = float3(AgxBack(s.r), AgxBack(s.g), AgxBack(s.b));
	return AgxOut(exp2(l * (AgxHigh - AgxLow) + AgxLow));
}

float FabulaAgxPass(float4 position : SV_Position, float2 texcoord : TexCoord) : SV_Target
{
	// the curve only rises, so halving toward where it meets this texel's
	// value finds its inverse there. Every frame, which costs 256 pixels
	float target = AgxFloor + (AgxTop - AgxFloor) * (texcoord.x * 256.0 - 0.5) / 255.0;
	float low = 0.0;
	float high = 1.0;
	[unroll] for (int k = 0; k < 24; k++)
	{
		float mid = 0.5 * (low + high);
		if (AgxCurve(mid.xxx).x < target)
			low = mid;
		else
			high = mid;
	}
	return 0.5 * (low + high);
}

float4 FabulaBrightPass(float4 position : SV_Position, float2 texcoord : TexCoord) : SV_Target
{
	// LR's brightest sits around three quarters, so its glow starts at half. XIII
	// and XIII-2 start a touch lower, so a lit wall glows as well as the sky
	float4 c = tex2D(FabulaQuarter, texcoord);
	if (Filmic)
	{
		// as light, held to 4 since a clipped sky could have been anything over
		// white, from where it's a little past mid grey to where it's lit
		float3 light = min(AgxLight(saturate(c.rgb)), 4.0);
		return float4(light * smoothstep(0.6, 2.4, dot(light, float3(0.2126, 0.7152, 0.0722))), 1.0);
	}
#if FABULA_LIFT
	return float4(c.rgb * smoothstep(0.5, 0.85, c.a), 1.0);
#else
	return float4(c.rgb * smoothstep(0.45, 0.85, c.a), 1.0);
#endif
}

float4 FabulaGlowAcrossPass(float4 position : SV_Position, float2 texcoord : TexCoord) : SV_Target
{
	return Blur(FabulaGlow, texcoord, float2(8.0 * BUFFER_RCP_WIDTH, 0.0), 4.0);
}

float4 FabulaGlowDownPass(float4 position : SV_Position, float2 texcoord : TexCoord) : SV_Target
{
	return Blur(FabulaGlowSoft, texcoord, float2(0.0, 8.0 * BUFFER_RCP_HEIGHT), 4.0);
}

float4 FabulaWidePass(float4 position : SV_Position, float2 texcoord : TexCoord) : SV_Target
{
	// off the glow already blurred, so halving it again can't alias, and that
	// blur counts toward the width: 2 here, plus 5.66, is 6 at a sixteenth
	return tex2D(FabulaGlow, texcoord);
}

float4 FabulaWideAcrossPass(float4 position : SV_Position, float2 texcoord : TexCoord) : SV_Target
{
	return BlurWide(FabulaWide, texcoord, float2(16.0 * BUFFER_RCP_WIDTH, 0.0), 5.66);
}

float4 FabulaWideDownPass(float4 position : SV_Position, float2 texcoord : TexCoord) : SV_Target
{
	return BlurWide(FabulaWideSoft, texcoord, float2(0.0, 16.0 * BUFFER_RCP_HEIGHT), 5.66);
}

#if FABULA_LIFT
float4 FabulaCellPass(float4 position : SV_Position, float2 texcoord : TexCoord) : SV_Target
{
	// 16 bilinear taps over the cell, off a frame already blurred past a cell's
	// width, so a lamp or a line of HUD text can't decide it on its own
	const float2 cell = float2(1.0 / 32.0, 1.0 / 18.0);
	float lit = 0.0;
	float dark = 0.0;
	[unroll] for (int y = 0; y < 4; y++)
	{
		[unroll] for (int x = 0; x < 4; x++)
		{
			float3 c = tex2Dlod(FabulaQuarter, float4(texcoord + cell * ((float2(x, y) + 0.5) / 4.0 - 0.5), 0.0, 0.0)).rgb;
			lit += dot(c, float3(0.2126, 0.7152, 0.0722));
			dark += min(c.r, min(c.g, c.b));
		}
	}
	return float4(lit, dark, 0.0, 0.0) / 16.0;
}

float4 FabulaReadPass(float4 position : SV_Position, float2 texcoord : TexCoord) : SV_Target
{
	// the veil as XIII-2 reads it, a harmonic mean leaning on the darker cells; the
	// brightest cell, which is how much room the frame has under white; the mean; and
	// how much of the frame is plain black, off the middle twelve rows only, so a
	// letterboxed cutscene's bars don't count toward it
	float top = 0.0;
	float mean = 0.0;
	float sum = 0.0;
	float black = 0.0;
	[loop] for (int y = 0; y < 18; y++)
	{
		[loop] for (int x = 0; x < 32; x++)
		{
			float2 c = tex2Dlod(FabulaCell, float4((float2(x, y) + 0.5) / float2(32.0, 18.0), 0.0, 0.0)).rg;
			top = max(top, c.r);
			mean += c.r;
			sum += 1.0 / (c.g + 0.05);
			black += step(c.r, 0.02) * (y >= 3 && y < 15 ? 1.0 : 0.0);
		}
	}
	return float4(saturate(576.0 / sum - 0.05), top, mean / 576.0, black / 384.0);
}

float4 FabulaSettlePass(float4 position : SV_Position, float2 texcoord : TexCoord) : SV_Target
{
	float4 now = tex2Dlod(FabulaRead, float4(0.5, 0.5, 0.0, 0.0));
	float4 last = tex2Dlod(FabulaKept, float4(0.5, 0.5, 0.0, 0.0));
	// the first frame, or a reload, has nothing kept worth settling from
	bool kept = all(last.rgb >= 0.0) && all(last.rgb <= 1.0) && last.a == 1.0;
	// XIII-2's pace: down in 150ms, up in 400, by time, a hitch a tenth of a second at most
	float3 settle = 400.0 - 250.0 * step(now.rgb + 1e-6, last.rgb);
	float3 eased = lerp(last.rgb, now.rgb, 1.0 - exp(-clamp(FrameTime, 0.0, 100.0) / settle));
	return float4(kept ? eased : now.rgb, 1.0);
}

float4 FabulaKeptPass(float4 position : SV_Position, float2 texcoord : TexCoord) : SV_Target
{
	return tex2Dlod(FabulaSettled, float4(0.5, 0.5, 0.0, 0.0));
}

// LR's field HUD at 16:9, in screen fractions: the gauge with its bars bottom
// left, the map, clock and day count top right. Whole inside the box, then
// easing off over a fifth of the screen outside it, round at the corners. A
// short square feather was fine over grass and trees, but over a plain sky the
// vignette stopping at it drew the box
float HudBox(float2 uv, float4 box)
{
	// in screen heights, so it eases off as far across as it does down
	float2 aspect = float2(BUFFER_ASPECT_RATIO, 1.0);
	float2 extent = (box.zw - box.xy) * 0.5 * aspect;
	float2 off = abs((uv - (box.xy + box.zw) * 0.5) * aspect) - extent;
	return 1.0 - smoothstep(0.0, 0.2, length(max(off, 0.0)));
}

float HudMask(float2 uv)
{
	// anywhere but 16:9 the HUD isn't where these say, so it's left graded
	float fits = 1.0 - smoothstep(0.02, 0.04, abs(BUFFER_ASPECT_RATIO * 9.0 / 16.0 - 1.0));
	return fits * max(HudBox(uv, float4(0.015, 0.70, 0.36, 0.93)), HudBox(uv, float4(0.735, 0.065, 0.935, 0.48)));
}

// tanh from 0.85 so a bright end meets white at its slope rather than clipping
float Shoulder(float x)
{
	return x > 0.85 ? 0.85 + 0.15 * tanh((x - 0.85) / 0.15) : x;
}

// how far the frame is a flat field near white: the logo, the load menu's glow, a
// fade through white. The veil read is its darkest channel leaning on the darker
// cells, so it only gets this high when nearly every cell is near white, which no
// place in the field is. On a field that flat the vignette's falloff and the hole
// it leaves for the HUD show up as grey patches and a box, the glow puts a grey haze
// round dark text, and there's no texture for clarity to bring out. This frame's
// read or the settled one, whichever's higher, so it lets go the moment a white
// screen shows and eases back as the settled read comes down off it
float Flat()
{
	float now = tex2Dlod(FabulaRead, float4(0.5, 0.5, 0.0, 0.0)).r;
	float settled = tex2Dlod(FabulaSettled, float4(0.5, 0.5, 0.0, 0.0)).r;
	return smoothstep(0.55, 0.75, max(now, settled));
}

// how far the frame is a black page with a few bright things on it: the save and
// load menus, a fade through black. The dark look's glow is for lamps in a dark
// place, but on a page that black it blooms a lit save portrait out past its own
// box. Even a night sky or a cave is lit a little almost everywhere, so a frame
// only gets here with near half its cells at true black. This frame's read alone,
// since the menus hold still and the settle pass only eases the other three
float Blackout()
{
	return smoothstep(0.35, 0.55, tex2Dlod(FabulaRead, float4(0.5, 0.5, 0.0, 0.0)).a);
}
#endif

float3 FabulaLousPass(float4 position : SV_Position, float2 texcoord : TexCoord) : SV_Target
{
	float3 color = tex2D(ReShade::BackBuffer, texcoord).rgb;
	// the frame as it came in, which is what the quarter copy was made from
	float source = dot(color, float3(0.2126, 0.7152, 0.0722));

#if FABULA_HAZE
	// only a frame whose darkest level is well off black is hazy. On a big drop, a
	// cut from a bright place to a dark room or a flash ending, no more of it comes
	// off than this frame has, so the dark room isn't crushed while the level comes
	// down; a dark thing crossing for a frame or two just settles, rather than
	// flicker the rest of the frame. One lift per pixel, off its darkest channel and
	// eased in from black over twice the veil, so hues stay where they were and
	// nothing under it clips, and the rest scaled back up so white stays white
	float now = tex2Dlod(FabulaNow, float4(0.5, 0.5, 0.0, 0.0)).r;
	float settled = tex2Dlod(FabulaLevel, float4(0.5, 0.5, 0.0, 0.0)).r;
	float level = lerp(settled, min(settled, now + 0.02), smoothstep(0.08, 0.16, settled - now));
	float veil = min(Haze * level * smoothstep(0.08, 0.2, level), 0.25);
	float lift = veil * smoothstep(0.0, max(2.0 * veil, 1e-5), min(color.r, min(color.g, color.b)));
	color = (color - lift) / (1.0 - lift);
#endif

#if FABULA_LIFT
	float sourceTop = max(color.r, max(color.g, color.b));
	float sourceTint = (sourceTop - min(color.r, min(color.g, color.b))) / max(sourceTop, 1e-5);
	float4 frame = tex2Dlod(FabulaRead, float4(0.5, 0.5, 0.0, 0.0));
	float4 steady = tex2Dlod(FabulaSettled, float4(0.5, 0.5, 0.0, 0.0));

	#if !FABULA_HAZE
	// XIII-2's veil, bounded the same way on a big drop, and only off a lit frame:
	// LR's night is meant to be night. The lower of the two means, so a cut into a
	// dark room is a dark room from its first frame
	float level = lerp(steady.r, min(steady.r, frame.r + 0.02), smoothstep(0.08, 0.16, steady.r - frame.r));
	float day = smoothstep(0.3, 0.42, min(frame.b, steady.b));
	float veil = min(Haze * level * smoothstep(0.08, 0.2, level), 0.25) * day;
	float lift = veil * smoothstep(0.0, max(2.0 * veil, 1e-5), min(color.r, min(color.g, color.b)));
	color = (color - lift) / (1.0 - lift);
	#endif

	// the shadows down off the darkest channel, eased in from black over twice
	// as far, so hues stay put and nothing under it clips
	float low = Blacks * smoothstep(0.0, max(2.0 * Blacks, 1e-5), min(color.r, min(color.g, color.b)));
	color = (color - low) / (1.0 - low);

	// the top stretched on luma, so a colour keeps its hue, by however far the
	// frame's brightest region is from white and never more than Whites allows. Off
	// the settled read only: taking this frame's on the way up flicked the whole
	// frame down every time a fast pan slid sky into a cell, then let it creep back.
	// The shoulder is scaled so white still lands on white, so a flash the settled
	// read hasn't caught up with yet can't clip, it only rounds off a touch more
	float stretch = clamp(0.95 / max(steady.g, 1e-3), 1.0, 1.0 / (1.0 - Whites));
	float lit = dot(color, float3(0.2126, 0.7152, 0.0722));
	float shoulder = Shoulder(lit * stretch) / Shoulder(stretch);
	color *= shoulder / max(lit, 1e-5);

	// a saturated channel the scale took past white comes back toward luma
	// rather than clip, so a red lamp stays red instead of going orange
	float peak = max(color.r, max(color.g, color.b));
	color = peak > 1.0 ? shoulder + (color - shoulder) * saturate((1.0 - shoulder) / max(peak - shoulder, 1e-5)) : color;

	// how lit the place is, settled, so walking out of a corridor eases from the
	// dark look to the lit one over a moment instead of cutting between them
	float look = smoothstep(0.14, 0.3, steady.b);
	float vibrance = lerp(DarkVibrance, Vibrance, look);
	// a busy, darker ground behind a dark gauge and outlined numbers is what made
	// the HUD hard to read, so the added texture stays off it. The rest of the
	// grade goes over it, since a box of the ungraded game showed once it was hidden
	float clarity = lerp(DarkClarity, Clarity, look) * (1.0 - Hud * HudMask(texcoord)) * (1.0 - Flat());
	float warmth = lerp(DarkWarmth, Warmth, look);
#else
	float vibrance = Vibrance;
	float clarity = Clarity;
	float warmth = Warmth;
#endif

	float luma = dot(color, float3(0.2126, 0.7152, 0.0722));

	// Curves' smoothstep as an offset, negative under mid-grey and positive over it.
	// luma^6 * (1 - luma) is 0 at black and at white and peaks at 6/7, and 7^7 / 6^6
	// scales that peak to 1, so Highlights reads straight in luma
	float square = luma * luma;
	float bump = square * square * square * (1.0 - luma) * 17.651385;
	float graded = luma + Contrast * luma * (1.0 - luma) * (2.0 * luma - 1.0) - Highlights * bump;
	color += graded - luma;

	// the duller the colour the bigger the push, faded out over the brightest third
	// so the haze and the white rooms don't get tinted on top of everything else
	float top = max(color.r, max(color.g, color.b));
	float bottom = min(color.r, min(color.g, color.b));
	float push = vibrance * (1.0 - (top - bottom)) * (1.0 - smoothstep(0.65, 1.0, graded));

	// eased out over the last quarter of the way to black or white, so a dark blue
	// doesn't flick between no push and a full one a level apart, and up to Vibrance
	// 0.25 that's enough to keep every channel inside. Past that the push is capped
	// at the room this pixel has, the scale that lands its top channel on white or
	// its bottom one on black, so a strong push stops at the edge rather than
	// clipping a hue off. The shift above can still take a saturated colour's channel
	// past black or white, as Curves does: no push there, and it clips
	float edge = saturate(4.0 * min(bottom / max(top, 1e-5), (1.0 - top) / max(1.0 - bottom, 1e-5)));
	float room = min((1.0 - graded) / max(top - graded, 1e-5), graded / max(graded - bottom, 1e-5));
	color = graded + (color - graded) * min(1.0 + push * edge, max(room, 1.0));

#if FABULA_LIFT
	// white cloth and stone in shade, lit by the sky, are a little blue in the
	// game, and taking haze off and pushing vibrance makes that read as blue
	// cloth. What the game drew near neutral stays as near neutral as it drew
	// it. Mid tones only: a pale sky going bluer is the haze coming off
	float neutral = (1.0 - smoothstep(0.06, 0.18, sourceTint)) *
		smoothstep(0.25, 0.4, source) * (1.0 - smoothstep(0.7, 0.85, source));
	float nowTop = max(color.r, max(color.g, color.b));
	float nowSpread = nowTop - min(color.r, min(color.g, color.b));
	float keep = min(1.0, sourceTint * nowTop / max(nowSpread, 1e-5));
	float nowLuma = dot(color, float3(0.2126, 0.7152, 0.0722));
	color = nowLuma + (color - nowLuma) * lerp(1.0, keep, neutral);

#endif

	// the detail measured on the frame as it came in, before the stretch made it
	// bigger, and squashed so a hard edge (a sign, the HUD) gets far less than its
	// size. Weighted to the mids, where it's texture rather than a highlight
	float detail = source - tex2D(FabulaQuarter, texcoord).a;
	detail /= 1.0 + 4.0 * abs(detail);
	float mid = dot(color, float3(0.2126, 0.7152, 0.0722));
	color += clarity * detail * 4.0 * saturate(mid) * saturate(1.0 - mid);

	// signed by brightness and gone at black and white, along a tint with no luma
	// in it, so the light warms and the shade cools without either getting brighter
	float shade = saturate(dot(color, float3(0.2126, 0.7152, 0.0722)));
	color += warmth * (2.0 * shade - 1.0) * 4.0 * shade * (1.0 - shade) * float3(1.0, -0.1963, -1.0);

#if FABULA_LIFT
	// AgX, the glow and the vignette are FabulaShowPass's, off what this writes
	return saturate(color);
}

float3 FabulaShowPass(float4 position : SV_Position, float2 texcoord : TexCoord) : SV_Target
{
	float3 color = tex2D(ReShade::BackBuffer, texcoord).rgb;
	float4 steady = tex2Dlod(FabulaSettled, float4(0.5, 0.5, 0.0, 0.0));
	float look = smoothstep(0.14, 0.3, steady.b);
	float blank = Flat();
	// a lamp in the dark glows; a lit LR frame would only wash out. The settled
	// mean is slow to climb, so a fade into a white screen leans on Flat to stop it
	float glow = lerp(DarkGlow, Glow, look) * (1.0 - smoothstep(0.3, 0.55, steady.b)) * (1.0 - blank) * (1.0 - Blackout());
	float3 light = lerp(tex2D(FabulaGlow, texcoord).rgb, tex2D(FabulaWide, texcoord).rgb, Bloom);

	if (Filmic)
	{
		// exposure is for the mids and the shade. What the game already drew near
		// white keeps its level and takes no glow, so a lit sky or a skylight keeps
		// its gradient instead of going flat white
		float keep = smoothstep(0.55, 0.9, max(color.r, max(color.g, color.b)));
		float exposure = lerp(exp2(lerp(DarkExposure, Exposure, look)), 1.0, keep);
		color = AgxPunch(AgxLight(color) * exposure + glow * 1.5 * light * (1.0 - keep),
		                 lerp(DarkPunch, Punch, look), lerp(DarkPunchColour, PunchColour, look));
	}
	else
	{
		// screened and stretched the way the grade stretched the frame's top, so it
		// matches what it glows off
		float stretch = clamp(0.95 / max(steady.g, 1e-3), 1.0, 1.0 / (1.0 - Whites));
		color = 1.0 - (1.0 - color) * (1.0 - glow * saturate(light * stretch));
	}

	// by distance from the middle with the frame's shape kept, 1 at a corner
	float2 off = (texcoord - 0.5) * float2(1.0, 1.0 / BUFFER_ASPECT_RATIO);
	float corner = length(off) / length(float2(0.5, 0.5 / BUFFER_ASPECT_RATIO));
	color *= 1.0 - lerp(DarkVignette, Vignette, look) * smoothstep(0.45, 1.1, corner) * (1.0 - Hud * HudMask(texcoord)) * (1.0 - blank);
	return saturate(color);
}
#else
	// screened, so it can take a pixel toward white but never past it
	float3 light = lerp(tex2D(FabulaGlow, texcoord).rgb, tex2D(FabulaWide, texcoord).rgb, Bloom);

	// XIII and XIII-2 have no clock, so their light glows by day too. That bloom
	// off sunlit stone and crystal is most of what makes the look read
	float glow = Glow;
#if FABULA_HAZE
	// except on a page. XIII-2's title is light nearly everywhere, so the blurred
	// light lands on the logo's black lines too and greys the whole thing out, and
	// on the black save menu it blooms the lit card out past its own box. The field
	// never gets near either, so its glow is untouched
	float2 page = tex2Dlod(FabulaFlat, float4(0.5, 0.5, 0.0, 0.0)).rg;
	glow *= (1.0 - smoothstep(0.35, 0.55, page.x)) * (1.0 - smoothstep(0.35, 0.55, page.y));
#endif
	if (Filmic)
	{
		// added as light, so it builds up where it lands the way light does
		// and AgX rolls it off, rather than screening the frame toward grey
		color = AgxShow(AgxLight(saturate(color)) * exp2(Exposure) + glow * 1.5 * light);
	}
	else
	{
		color = 1.0 - (1.0 - saturate(color)) * (1.0 - glow * saturate(light));
	}

	return saturate(color);
}
#endif

#if FABULA_HAZE
technique FabulaLous < ui_label = "Fabula-Lous XIII-2"; ui_tooltip = "The preset's grade for XIII-2: the veil off hazy places, contrast, vibrance, local contrast, a soft glow, warm light, AgX."; >
#else
	#if FABULA_LIFT
technique FabulaLous < ui_label = "Fabula-Lous LR"; ui_tooltip = "The preset's grade for Lightning Returns, read off each frame: the top stretched as far as it has room, contrast, vibrance, local contrast, a glow at night, AgX with its Punchy look, and a gentler look in dark places than lit ones."; >
	#else
technique FabulaLous < ui_label = "Fabula-Lous"; ui_tooltip = "The preset's grade: contrast, a calmer bright end, vibrance, local contrast, a soft glow, warm light, AgX."; >
	#endif
#endif
{
#if FABULA_HAZE
	pass Dark
	{
		VertexShader = PostProcessVS;
		PixelShader = FabulaDarkPass;
		RenderTarget = FabulaDarkTex;
	}
	pass Grid
	{
		VertexShader = PostProcessVS;
		PixelShader = FabulaGridPass;
		RenderTarget = FabulaGridTex;
	}
	pass Rows
	{
		VertexShader = PostProcessVS;
		PixelShader = FabulaRowsPass;
		RenderTarget = FabulaRowsTex;
	}
	pass Cols
	{
		VertexShader = PostProcessVS;
		PixelShader = FabulaColsPass;
		RenderTarget = FabulaColsTex;
	}
	pass Now
	{
		VertexShader = PostProcessVS;
		PixelShader = FabulaNowPass;
		RenderTarget = FabulaNowTex;
	}
	pass Level
	{
		VertexShader = PostProcessVS;
		PixelShader = FabulaLevelPass;
		RenderTarget = FabulaLevelTex;
	}
	pass Keep
	{
		VertexShader = PostProcessVS;
		PixelShader = FabulaKeepPass;
		RenderTarget = FabulaLastTex;
	}
	pass Flat
	{
		VertexShader = PostProcessVS;
		PixelShader = FabulaFlatPass;
		RenderTarget = FabulaFlatTex;
	}
#endif
	pass Quarter
	{
		VertexShader = PostProcessVS;
		PixelShader = FabulaQuarterPass;
		RenderTarget = FabulaQuarterTex;
	}
	pass Across
	{
		VertexShader = PostProcessVS;
		PixelShader = FabulaAcrossPass;
		RenderTarget = FabulaSoftTex;
	}
	pass Down
	{
		VertexShader = PostProcessVS;
		PixelShader = FabulaDownPass;
		RenderTarget = FabulaQuarterTex;
	}
#if FABULA_LIFT
	pass Cell
	{
		VertexShader = PostProcessVS;
		PixelShader = FabulaCellPass;
		RenderTarget = FabulaCellTex;
	}
	pass Read
	{
		VertexShader = PostProcessVS;
		PixelShader = FabulaReadPass;
		RenderTarget = FabulaReadTex;
	}
	pass Settle
	{
		VertexShader = PostProcessVS;
		PixelShader = FabulaSettlePass;
		RenderTarget = FabulaSettledTex;
	}
	pass Kept
	{
		VertexShader = PostProcessVS;
		PixelShader = FabulaKeptPass;
		RenderTarget = FabulaKeptTex;
	}
#endif
	pass Agx
	{
		VertexShader = PostProcessVS;
		PixelShader = FabulaAgxPass;
		RenderTarget = FabulaAgxTex;
	}
	pass Bright
	{
		VertexShader = PostProcessVS;
		PixelShader = FabulaBrightPass;
		RenderTarget = FabulaGlowTex;
	}
	pass GlowAcross
	{
		VertexShader = PostProcessVS;
		PixelShader = FabulaGlowAcrossPass;
		RenderTarget = FabulaGlowSoftTex;
	}
	pass GlowDown
	{
		VertexShader = PostProcessVS;
		PixelShader = FabulaGlowDownPass;
		RenderTarget = FabulaGlowTex;
	}
	pass Wide
	{
		VertexShader = PostProcessVS;
		PixelShader = FabulaWidePass;
		RenderTarget = FabulaWideTex;
	}
	pass WideAcross
	{
		VertexShader = PostProcessVS;
		PixelShader = FabulaWideAcrossPass;
		RenderTarget = FabulaWideSoftTex;
	}
	pass WideDown
	{
		VertexShader = PostProcessVS;
		PixelShader = FabulaWideDownPass;
		RenderTarget = FabulaWideTex;
	}
#if FABULA_LIFT
	pass Grade
	{
		VertexShader = PostProcessVS;
		PixelShader = FabulaLousPass;
	}
	pass
	{
		VertexShader = PostProcessVS;
		PixelShader = FabulaShowPass;
	}
#else
	pass
	{
		VertexShader = PostProcessVS;
		PixelShader = FabulaLousPass;
	}
#endif
}
