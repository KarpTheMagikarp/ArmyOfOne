// LR's AO, compiled at startup for vs_3_0 / ps_3_0. Everything reads the game's own
// linear depth (an R32F the size of the frame, view distance in world units), so
// there's no projection to undo: a pixel's view position is its screen position
// stretched by its depth and the field of view.

float4 Pixel : register(c0);    // xy: 1 / target size, zw: half a pixel in clip space
float4 Shape : register(c1);    // x: radius, y: strength, z: tan of half the vertical fov, w: aspect
float4 Fade : register(c2);     // x, y: where it fades out, z: anything this far is sky, w: angle bias
float4 Step : register(c3);     // xy: 1 / depth size, zw: blur direction in uv
float4 Lit : register(c4);      // x, y: the brightness a lit surface eases in over, z: how much it's spared
float4 Near : register(c5);     // x, y: where the AO fades in past the camera, off when y <= x

sampler2D Depth : register(s0);
sampler2D Ao : register(s1);
sampler2D Scene : register(s2);

struct VsOut {
    float4 pos : POSITION;
    float2 uv : TEXCOORD0;
};

VsOut Quad(float3 pos : POSITION, float2 uv : TEXCOORD0) {
    VsOut o;
    o.pos = float4(pos.xy + Pixel.zw, 0.0, 1.0);
    o.uv = uv;
    return o;
}

// snapped to the texel actually read, so a surface's position and the depth it was
// built from agree. Off by half a texel is enough for flat ground to shade itself
float2 Snap(float2 uv) {
    float2 size = 1.0 / Step.xy;
    return (floor(uv * size) + 0.5) * Step.xy;
}

float DepthAt(float2 uv) {
    return tex2Dlod(Depth, float4(uv, 0.0, 0.0)).r;
}

bool Solid(float z) {
    return z > 0.0 && z < Fade.z;
}

float3 ViewAt(float2 uv, float z) {
    float2 ndc = uv * float2(2.0, -2.0) + float2(-1.0, 1.0);
    return float3(ndc * float2(Shape.z * Shape.w, Shape.z) * z, z);
}

// Horizon style AO: every tap counts by how steeply it rises off the surface's
// tangent plane, past an angle bias, fading out with distance. The bias is what keeps
// characters clean: a coat's folds and an arm in front of it sit at shallow angles,
// while a wall meeting the floor is close to ninety degrees. Twelve taps on a spiral,
// turned per pixel by interleaved gradient noise so the blur eats the grain
float4 Occlusion(float2 uv : TEXCOORD0, float2 vpos : VPOS) : COLOR {
    uv = Snap(uv);
    float z = DepthAt(uv);
    if (!Solid(z)) return float4(1.0, z, 0.0, 0.0);
    float3 p = ViewAt(uv, z);

    // the normal off whichever neighbour is nearer in depth each way, so a
    // silhouette doesn't tilt the surface behind it
    float2 d = Step.xy * 2.0;
    float zr = DepthAt(uv + float2(d.x, 0.0));
    float zl = DepthAt(uv - float2(d.x, 0.0));
    float zd = DepthAt(uv + float2(0.0, d.y));
    float zu = DepthAt(uv - float2(0.0, d.y));
    float3 dx = abs(zr - z) < abs(z - zl) ? ViewAt(uv + float2(d.x, 0.0), zr) - p : p - ViewAt(uv - float2(d.x, 0.0), zl);
    float3 dy = abs(zd - z) < abs(z - zu) ? ViewAt(uv + float2(0.0, d.y), zd) - p : p - ViewAt(uv - float2(0.0, d.y), zu);
    float3 n = normalize(cross(dx, dy));
    n = n.z > 0.0 ? -n : n;

    float r = Shape.x;
    // the radius on screen, as a share of the frame's height, held back up close
    float reach = min(r / (2.0 * z * Shape.z), 0.08);
    float turn = 6.2831853 * frac(52.9829189 * frac(dot(vpos, float2(0.06711056, 0.00583715))));
    float sum = 0.0;
    [unroll] for (int i = 0; i < 12; i++) {
        float a = (i + 0.5) / 12.0;
        float angle = a * 6.2831853 * 3.0 + turn;
        float2 at = Snap(uv + float2(cos(angle) / Shape.w, sin(angle)) * (reach * a));
        float zs = DepthAt(at);
        // off screen there's nothing to know, and clamping would make the edge row up one
        bool inside = all(at > 0.0) && all(at < 1.0);
        if (inside && Solid(zs)) {
            float3 v = ViewAt(at, zs) - p;
            float span = length(v);
            float rise = dot(v, n) / max(span, 1e-4);
            sum += saturate((rise - Fade.w) / (1.0 - Fade.w)) * saturate(1.0 - span * span / (r * r));
        }
    }
    float ao = saturate(1.0 - Shape.y * sum / 12.0);
    return float4(ao, z, 0.0, 0.0);
}

// nine taps along Step.zw, each weighed by how close its depth is, so the shade
// of a wall doesn't bleed onto whoever's standing in front of it
float4 Blur(float2 uv : TEXCOORD0) : COLOR {
    float2 here = tex2Dlod(Ao, float4(uv, 0.0, 0.0)).rg;
    if (!Solid(here.y)) return float4(here, 0.0, 0.0);
    float sum = here.x;
    float total = 1.0;
    [unroll] for (int k = 1; k <= 4; k++) {
        float g = exp(-k * k / 8.0);
        float2 a = tex2Dlod(Ao, float4(uv + Step.zw * k, 0.0, 0.0)).rg;
        float2 b = tex2Dlod(Ao, float4(uv - Step.zw * k, 0.0, 0.0)).rg;
        float wa = g * saturate(1.0 - abs(a.y - here.y) / (0.04 * here.y));
        float wb = g * saturate(1.0 - abs(b.y - here.y) / (0.04 * here.y));
        sum += a.x * wa + b.x * wb;
        total += wa + wb;
    }
    return float4(sum / total, here.y, 0.0, 0.0);
}

// back up to the frame: the four half size texels around this pixel, each by
// how close it is and how close its depth is, then multiplied into the frame
float4 Apply(float2 uv : TEXCOORD0) : COLOR {
    float z = DepthAt(uv);
    if (!Solid(z)) return float4(1.0, 1.0, 1.0, 1.0);
    float2 size = 1.0 / (Step.xy * 2.0);
    float2 pos = uv * size - 0.5;
    float2 base = floor(pos);
    float2 t = pos - base;
    float sum = 0.0;
    float total = 0.0;
    [unroll] for (int j = 0; j < 4; j++) {
        float2 o = float2(j % 2, j / 2);
        float2 s = tex2Dlod(Ao, float4((base + o + 0.5) / size, 0.0, 0.0)).rg;
        float w = (o.x > 0.5 ? t.x : 1.0 - t.x) * (o.y > 0.5 ? t.y : 1.0 - t.y);
        w *= saturate(1.0 - abs(s.y - z) / (0.04 * z)) + 1e-4;
        sum += s.x * w;
        total += w;
    }
    float ao = sum / total;
    float fade = 1.0 - smoothstep(Fade.x, Fade.y, z);
    // the camera sits a few metres behind Lightning, so this is mostly her
    if (Near.y > Near.x) fade *= smoothstep(Near.x, Near.y, z);
    // AO is ambient light that can't get in. Where a lamp already lights the
    // surface directly there's little ambient left to lose, so it keeps its level
    float3 colour = tex2Dlod(Scene, float4(uv, 0.0, 0.0)).rgb;
    float lit = smoothstep(Lit.x, Lit.y, dot(colour, float3(0.2126, 0.7152, 0.0722)));
    float shade = lerp(1.0, ao, fade * (1.0 - Lit.z * lit));
    return float4(shade, shade, shade, 1.0);
}
