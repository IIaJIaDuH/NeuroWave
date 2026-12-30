#pragma once
#include "stage.h"

// Art is measured in the 1254x1254 reference camera. Negative Z goes away.
struct Rig {
    Map coat{624, W}, head, original{419, 646};
    Rig(const unsigned char *rgb) {
        // Flood only the exterior ink and the holes between the fingers / headband.
        // Dark fabric and the inner strokes of the hair are opaque.
        vector<float> matte(W * W, 1);
        vector<int> todo;
        auto enqueue = [&](int x, int y) {
            if (x < 0 || x >= W || y < 0 || y >= W)
                return;
            int i = x + y * W;
            if (matte[i] < 1)
                return;
            float d = abs(rgb[3 * i] - 6) + abs(rgb[3 * i + 1] - 7) + abs(rgb[3 * i + 2] - 21);
            matte[i] = smooth(7, 20, d);
            if (d < 13)
                todo.push_back(i);
        };
        for (int i = 0; i < W; i++) {
            enqueue(i, 0);
            enqueue(0, i);
            enqueue(W - 1, i);
        }
        enqueue(280, 318);
        enqueue(969, 392);
        enqueue(157, 620);
        enqueue(223, 726);
        for (size_t i = 0; i < todo.size(); i++) {
            int x = todo[i] % W, y = todo[i] / W;
            enqueue(x - 1, y);
            enqueue(x + 1, y);
            enqueue(x, y - 1);
            enqueue(x, y + 1);
        }
        Path edge(-20, -4);
        edge.line(1270, -4);
        edge.line(1270, 714);
        edge.line(1067, 714);
        edge.curve(1047, 752, 1015, 764, 999, 769);
        edge.curve(991, 772, 952, 784, 929, 784);
        edge.curve(903, 784, 886, 781, 873, 775);
        edge.curve(860, 820, 874, 881, 867, 902);
        edge.curve(854, 939, 811, 929, 716, 930);
        edge.curve(655, 929, 656, 918, 604, 875);
        edge.curve(535, 821, 464, 806, 451, 770);
        edge.line(448, 729);
        edge.curve(388, 759, 317, 758, 275, 735);
        edge.curve(236, 707, 231, 694, 214, 710);
        edge.curve(210, 728, 194, 731, 200, 756);
        edge.line(198, 777);
        edge.curve(240, 805, 294, 926, 224, 1012);
        edge.curve(218, 1021, 219, 1019, 222, 1034);
        edge.curve(204, 1096, 183, 1140, 163, 1154);
        edge.line(139, 1203);
        edge.line(170, 1260);
        edge.line(-20, 1260);
        auto sel = edge.mask();
        for (int y = 0; y < W; y++)
            for (int x = 0; x < W; x++) {
                int i = y * W + x;
                float m = sel[i];
                V c{float(rgb[i * 3]), float(rgb[i * 3 + 1]), float(rgb[i * 3 + 2])};
                float bg = matte[i];
                head(x, y) = {c, bg * m};
                if (y >= original.first && y < original.limit)
                    original(x, y) = head(x, y);
                if (y < coat.first)
                    continue;
                // Continue the shadowed areas of the neck and lining behind the jaw.
                V under = {6, 6, 15};
                float neck = smooth(664, 686, y) * smooth(365, 370, x + (y - 733) * .17f) * smooth(830, 818, x);
                float hood =
                    smooth(749, 755, y - .00025f * sq(x - 594)) * smooth(136, 192, x) * smooth(950, 927, x);
                float arm = smooth(765, 868, y) * smooth(322, 210, x);
                float height = max(arm, max(neck, hood));
                under = mix(under, {1, 10, 8}, neck);
                under =
                    mix(under, {0, 122, 137}, neck * smooth(441, 366, x + (y - 733) * .17f) * smooth(728, 768, y));
                if (y > 1200 && x < 200)
                    under = V{10, 11, 21};
                float blend = m;
                if (x >= 263 && x <= 465 && y < 767)
                    blend = max(m, smooth(756, 748, y) * smooth(263, 295, x) * smooth(465, 433, x));
                coat(x, y) = {mix(c, under, blend), interp(bg, height, blend)};
            }
    }
};
struct Joint {
    Pose p;
    float sy, cy, sp, cp, sr, cr;
    Joint(Pose pose)
        : p(pose), sy(sinf(p.yaw)), cy(cosf(p.yaw)), sp(sinf(p.pitch)), cp(cosf(p.pitch)), sr(sinf(p.roll)),
          cr(cosf(p.roll)) {}
    V camera(V v) const { return V{627 + p.pan, 627, 0} + (v - V{627, 588, 0}) * p.zoom; }
    V torso(float x, float y) const {
        float tension = smooth(1280, 770, y), side = std::clamp((x - 540) / 580, -1.f, 1.f);
        float lift = p.shoulder * (.64f + side * .69f);
        float chain = bell((x - 755) / 146) * bell((y - 1126) / 94);
        return camera({x + p.sway * (.53f * tension + .15f) + chain * 5 * sinf(PI * p.b),
                       y + (lift + 4 * sinf(p.b * PI * .5f)) * tension + chain * 6 * sinf(TAU * (p.b - .2f)), 0});
    }
    // Curved front skull, earcups, the crest of hair, cheekbones, jaw and nose.
    static float depth(float x, float y) {
        float crown = bell((y - 125) / 173);
        float skull = 296 - 182 * sq((x - 709) / 430) - 72 * sq((y - 545) / 515);
        float jaw = 103 * bell((x - 743) / 172) * bell((y - 854) / 123);
        float nose = 84 * bell((x - 789) / 66) * bell((y - 622) / 60);
        float lens = 54 * bell((x - 715) / 260) * bell((y - 541) / 85);
        float z = skull + crown * (94 * bell((x - 836) / 231) - 62) + jaw + nose + lens;
        float cup = smooth(502, 368, x) * smooth(263, 403, y), far = smooth(856, 1060, x) * smooth(300, 466, y);
        z = interp(z, 144 + 48 * bell((x - 216) / 168), cup);
        z = interp(z, -54, far);
        float glass = smooth(466, 541, x) * smooth(1069, 980, x) * smooth(406, 479, y - .13f * (x - 531)) *
                      smooth(700, 607, y);
        return interp(z, 343 - .00133f * sq(x - 662), glass);
    }
    // Shape of the head at one point. It does not depend on the pose, so the
    // mesh is measured once and only bent on every frame.
    struct Rest {
        float z, brow, cheek, corner, mandible, hair, arm, finger;
    };
    static Rest rest(float x, float y) {
        Rest r;
        r.z = depth(x, y);
        // Left brow, crescent of cheek, smile corners and hinged mandible.
        r.brow = bell((x - 609) / 87) * bell((y - 389) / 53);
        r.cheek = bell((x - 607) / 79) * bell((y - 675) / 58);
        r.corner = bell((x - 858) / 41) * bell((y - 694) / 44);
        r.mandible = smooth(699, 751, y) * smooth(488, 640, x) * smooth(895, 842, x);
        r.hair = bell((x - 810) / 303);
        r.arm = smooth(358, 247, x) * smooth(630, 1140, y);
        r.finger = smooth(351, 325, x) * smooth(703, 629, y) * smooth(372, 464, y);
        return r;
    }
    V rig(float x, float y) const { return rig(x, y, rest(x, y)); }
    V rig(float x, float y, const Rest &r) const {
        float z = r.z, brow = r.brow, cheek = r.cheek, corner = r.corner, mandible = r.mandible;
        float chin_angle = p.jaw * .0037f * mandible;
        float px = x - 621 + p.arch * 3 * brow - p.smile * 10 * cheek + 5 * p.smile * corner;
        float py = y - 720 - 18 * p.arch * brow - p.smile * (13 * cheek + 7 * corner) + 282 * sinf(chin_angle) +
                   p.hair * bell((y - 35) / 123) * r.hair;
        z -= sinf(chin_angle) * (y - 620);
        // All points lie on the rest-camera rays before yaw, pitch and roll.
        constexpr float focal = 2660.f;
        float f = 1 - z / focal;
        px *= f;
        py *= f;
        float X = cy * px + sy * z, Z = -sy * px + cy * z;
        float Y = cp * py + sp * Z;
        Z = cp * Z - sp * py;
        float k = focal / (focal - Z);
        float dx = 621 + (X * cr - Y * sr) * k + p.sway;
        float dy = 720 + (X * sr + Y * cr) * k + p.drop;
        // The two fingers are constrained to the vinyl cup. The wrist follows
        // a shorter arc, with the forearm anchored below the frame.
        float arm = r.arm, finger = r.finger;
        dx += finger * p.brace * 6.4f;
        dy -= finger * p.brace * 5.1f;
        dx = interp(dx, x + 7 * sinf(.5f * PI * p.b) + p.brace * 11, arm);
        dy = interp(dy, y + p.shoulder * .3f, arm);
        return camera({dx, dy, Z});
    }
};
float cubic(float a, float b, float c, float d, float t) {
    float s = 1 - t;
    return a * s * s * s + 3 * b * s * s * t + 3 * c * s * t * t + d * t * t * t;
}
// Hand-drawn upper lids occlude the iris, then meet the lower lash line.
// Each eye has its own lash curve and foreshortening.
void lid(Map &dst, const Map &src, bool left, float closed, float glance) {
    float x1 = left ? 578 : 812, x2 = left ? 714 : 904;
    for (int x = int(x1); x <= int(x2); x++) {
        float u = (x - x1) / (x2 - x1);
        float top = left ? cubic(457, 447, 464, 504, u) : cubic(524, 505, 500, 516, u);
        float bottom = left ? cubic(458, 501, 493, 504, u) : cubic(524, 524, 555, 516, u);
        float arc = sinf(PI * u);
        float meet = bottom - arc * 4.f;
        float h = interp(top, meet, closed);
        for (int y = int(top) - 7; y < bottom + 5; y++) {
            V &col = dst(x, y).c;
            float f = smooth(top - 2, top + 3, y) * smooth(bottom + 1, bottom - 1, y);
            float shift = glance * (left ? 8 : 6) * smooth(0, .26, u) * smooth(1, .74, u);
            if (f > 0)
                col = mix(col, src.sample(x - shift, y).c, f);
            if (closed > .001f) {
                float hold = smooth(.00f, .25f, closed);
                float fill = smooth(top - 6, top - 2, y) * smooth(h + 2, h - 1, y) * hold;
                float shade = .32f + .42f * arc + .15f * sinf(x * .16f + y * .04f);
                V skin = mix({9, 23, 13}, {116, 153, 45}, shade * (left ? 1 : .72f));
                skin = skin * (.64f + .38f * smooth(h, h - 11, y));
                col = mix(col, skin, fill);
                float lash = hold * smooth(5.4f * arc + 1, 2.9f * arc, fabsf(y - h));
                col = mix(col, {5, 5, 8}, lash);
                if (closed > .75f && y > h + 1 && y <= bottom + 1)
                    col = mix(col, {8, 12, 8}, smooth(.75f, .97f, closed));
            }
        }
    }
}
// Pixels of the two glasses with the antialiased edge. The outline is part of the art.
struct Lens {
    int x, y;
    float upper, v;
};
vector<Lens> lens_mask() {
    vector<Lens> mask;
    for (int y = 467; y <= 637; y++)
        for (int x = 513; x <= 1004; x++) {
            float lower, upper;
            if (x < 707) {
                upper = 467 + .212f * (x - 525);
                lower = 612 - .0013f * sq(x - 715);
            } else if (x < 784) {
                upper = 506 + .16f * (x - 707);
                lower = 614 - .78f * (x - 707);
            } else if (x < 824) {
                upper = 519 + .145f * (x - 784);
                lower = 552 + .126f * (x - 784);
            } else if (x < 851) {
                upper = 525 + .09f * (x - 824);
                lower = 557 + 2.84f * (x - 824);
            } else {
                upper = 528 + .115f * (x - 851);
                lower = 635 - .00073f * sq(x - 891);
            }
            float v = smooth(upper + 1, upper + 5, y) * smooth(lower, lower - 4, y) *
                      smooth(524, 529, x + .09f * (y - 469)) * smooth(1002, 997, x + .40f * (y - 548)) *
                      smooth(514, 524, x - .24f * (y - 524));
            if (v < .0001f)
                continue;
            mask.push_back({x, y, upper, v});
        }
    return mask;
}
void lenses(Map &tex, const Pose &p) {
    static const vector<Lens> mask = lens_mask();
    float t = p.b;
    for (const Lens &m : mask) {
        int x = m.x, y = m.y;
        float upper = m.upper, v = m.v;
        V &c = tex(x, y).c;
        float sweep = x + (y - 526) * .54f - 410 - 715 * p.sweep;
        // The player never sends a sweep, it is parked outside the glass.
        float shine = p.sweep >= 2 ? 0 : bell(sweep / 29) * .36f + bell((sweep - 49) / 5) * .68f;
        bool l = x < 720;
        float k = l ? (x - 539 + (y - 570) * .16f) / 16.f : (985 - x - (y - 550) * .33f) / 16.f;
        float yb = l ? 578 + .31f * (x - 545) : 630 - .001f * sq(x - 895);
        if (k >= 0 && k < 7 && y <= yb + 1 && y >= upper + 5) {
            int index = int(k);
            float h = yb - y;
            float amp = p.analyzed ? 0 : (.5f + .22f * sinf(t * TAU * 1.5f + index * 1.27f + (l ? 0 : 2)) +
                         .115f * sinf(t * TAU * 3.25f - index * .95f) + .34f * p.kick + .09f * p.power);
            float high = (yb - upper - 8) *
                         (p.analyzed ? p.bands[l ? index : 6 - index] : sat(amp) * (1 - index * .084f));
            float bar =
                smooth(.46, .29, fabsf(k - index - .5f)) * smooth(high + 2, high - 1, h) * smooth(-3, 1, h);
            float room = smooth(5, 11, h) * smooth(6.9, 5.25, k);
            V glass = l ? V{47, 14, 98} : V{50, 5, 65};
            float isLed = l ? smooth(55, 137, c.y) : smooth(137, 237, c.x);
            c = mix(c, glass, room * isLed * .9f);
            c = c + (l ? ice : pink) * (bar * (.63f + .48f * smooth(0, 1.8, wrap(h, 9))));
        }
        c = c + V{141, 202, 254} * (shine * v) + V{26, 15, 52} * (v * p.kick);
    }
}
