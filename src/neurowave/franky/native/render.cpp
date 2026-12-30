#include "franky.h"
#include <fstream>
#include <iostream>
#include <random>
#ifdef __GLIBC__
#include <malloc.h>
#endif

// The still part of the backdrop. Only its brightness follows the music.
struct Backdrop {
    float glow, pattern;
    V side;
};
vector<Backdrop> backdrop(const Stage &s) {
    vector<Backdrop> cells;
    cells.reserve(s.canvas.size());
    for (int y = 0; y < s.n; y++)
        for (int x = 0; x < s.n; x++) {
            float u = x / s.scale, v = y / s.scale;
            float glow = sat(1.18f - sq((u - 620) / 832) - sq((v - 490) / 664));
            float pattern = .5f + .5f * sinf((u + v) * .3f) * cosf((u - v) * .3f);
            cells.push_back({glow, pattern, mix(ice, pink, smooth(365, 870, u))});
        }
    return cells;
}
void background(Stage &s, const Pose &p) {
    float b = p.b;
    static const vector<Backdrop> still = backdrop(s);
    for (size_t i = 0; i < still.size(); i++) {
        const Backdrop &c = still[i];
        s.canvas[i] = V{5, 5, 16} + V{11, 8, 17} * c.glow +
                      c.side * (c.glow * c.glow * (.2f + .25f * p.kick + .33f * p.charge + .078f * c.pattern));
    }
    // Concentric grooves of a record orbit behind the performer.
    float r0 = 542 + p.kick * 11 + p.power * 17 + 18 * p.build;
    V centre{644 + 8 * cosf(b * PI * .5f), 563 + 12 * cosf(b * PI), 0};
    for (int i = 0; i < 184; ++i) {
        float a = i * TAU / 184 + .015f * sinf(b * PI / 2);
        V d{cosf(a), sinf(a), 0};
        if (fabsf(d.x) < .45f && d.y > 0)
            continue;
        V hue = mix(ice, pink, smooth(-.56, .56, d.x));
        float intensity = .5f + .36f * sinf(a * 7 + b * PI * .5f);
        float amp = .45f + .19f * cosf(i * .76f + b * PI * 1.5f) + .16f * sinf(i * .32f + b * TAU) +
                    .16f * cosf(i * 3.f - b * PI);
        float high = 13 + amp * (40 + 82 * p.kick + 27 * p.power + 80 * p.build);
        s.stroke(centre + d * r0, centre + d * (r0 + high), i % 4 == 0 ? 5 : 3,
                 hue * ((.18f + .44f * p.power + .22f * p.kick) * intensity), .46f);
        V next{cosf(a + TAU / 184), sinf(a + TAU / 184), 0};
        for (int j = 0; j < 3; ++j) {
            float r = r0 - 10 - j * 12;
            float stripe = powf(.5f + .5f * cosf(3 * a + b * PI * .5f + j * .25f), 7);
            if (j == 1 && i % 4 == 0)
                continue;
            s.stroke(centre + d * r, centre + next * r, 1.6f + j * .42f,
                     hue * ((.09f + .56f * stripe) * (.9f + p.charge)));
        }
    }
    std::minstd_rand rng(228);
    for (int i = 0; i < 140; i++) {
        float a = TAU * (rng() % 8192) / 8192 + .055f * sinf(PI * .5f * b),
              k = wrap((rng() % 999) / 999.f + b / 8, 1);
        float r = 425 + 560 * k;
        V d{cosf(a), sinf(a), 0}, v = centre + d * r;
        V hue = i % 6 == 0 ? amber : (d.x < 0 ? ice : pink);
        s.stroke(v, v + d * (3 + (rng() % 13) + 32 * p.charge), 1 + (rng() % 36) * .066f,
                 hue * (sinf(PI * k) * (.42f + .3f * p.power)), .1f);
    }
}
void lightning(Stage &s, V a, V b, float alpha, float t, V hue, int seed) {
    if (alpha < .01f)
        return;
    std::minstd_rand rng(13 * seed + int(t * 15));
    V d = b - a, n{d.y, -d.x, 0}, last = a;
    for (int i = 1; i <= 17; i++) {
        float f = i / 17.f;
        V point = a + d * f + n * (sinf(PI * f) * ((rng() % 101) - 50.f) * .00145f);
        s.stroke(last, point, 12, hue * (alpha * .13f));
        s.stroke(last, point, 5.2f, hue * (alpha * .55f));
        s.stroke(last, point, 1.9f, V{182, 250, 252} * alpha);
        if (i % 4 == 1)
            s.stroke(point, point + (d + n) * .093f, 2, hue * (alpha * .67f), 0);
        last = point;
    }
}
void finish(Stage &s, const Joint &j) {
    const Pose &p = j.p;
    auto point = [&](float x, float y) { return j.rig(x, y); };
    float energy = .11f + p.kick * .34f + p.charge * .32f;
    V cup = point(250, 550);
    s.glow(cup, 129, 154, ice * energy);
    s.glow(cup, 42, 72, white * (energy * .4f));
    // The two LED runners follow the actual foreshortened vinyl rim.
    for (int i = 0; i < 120; i++) {
        float a = TAU * i / 120.f;
        // Back segment is covered by the fingertips.
        if (a > .36f && a < 1.97f)
            continue;
        if (a > 2.0f && a < 4.31f)
            continue;
        float r = 1.0f;
        auto rim = [&](float q) { return point(264 + 92 * r * cosf(q) + 22 * sinf(q), 558 + 157 * sinf(q)); };
        float k = powf(.5f + .5f * cosf(a * 3 - PI * p.b), 7.f);
        s.stroke(rim(a), rim(a + TAU / 120), 3.4f, ice * ((.39f + .68f * p.power + .31f * p.kick) * k));
    }
    for (int i = 0; i < 2; i++) {
        V a = i ? point(848, 520) : point(637, 474);
        float f = (1 - (i ? p.winkR : p.winkL)) * (p.kick * .52f + p.charge + .12f * p.power);
        s.glow(a, 48, 25, amber * f);
        s.glow(a, 94, 6, amber * (f * .51f));
        if (f > .12f)
            s.glow(a, 13, 9, white * (f * .51f));
    }
    s.glow(point(573, 562), 104, 86, ice * (.26f * p.kick + .16f * p.charge));
    s.glow(point(947, 599), 99, 95, pink * (.37f * p.kick + .2f * p.charge));
    if (p.glint > .02f)
        s.star(point(701, 714), p.glint * 46, amber, .12f + p.b * .57f);
    if (p.sweep < 1.12f) {
        float x = 410 + 715 * p.sweep;
        float k = smooth(514, 566, x) * smooth(1004, 953, x);
        if (k > .04f)
            s.star(point(x, 469 + (x - 525) * .214f - .000114f * sq(x - 525)), k * 35, ice, .21f);
    }
    if (p.charge > .005f) {
        V pin = point(582, 210), bend = point(608, 321), end = point(881, 367);
        s.glow(pin, 97, 90, ice * (p.charge * .94f));
        s.glow(bend, 68, 68, ice * (p.charge * .58f));
        s.glow(end, 72, 64, pink * (p.charge * .77f));
        lightning(s, pin, bend, p.charge, p.b, ice, 7);
        lightning(s, bend, end, p.charge, p.b, pink, 13);
        V jack = point(380, 453), tip = point(252, 267);
        lightning(s, jack, point(325, 355), p.charge, p.b, ice, 22);
        lightning(s, point(325, 355), tip, p.charge, p.b, ice, 33);
        lightning(s, tip, point(72, 202), p.charge * .8f, p.b, ice, 11);
        lightning(s, point(1027, 449), point(1249, 284), .84f * p.charge, p.b, pink, 17);
        s.star(jack, 37 * p.charge, ice, .28f);
    }
    s.glow({60, 440, 0}, 572, 801, ice * (.13f * p.kick + .57f * p.flash));
    s.glow({1170, 559, 0}, 465, 965, pink * (.13f * p.kick + .56f * p.flash));
}
void draw(Rig &r, Stage &stage, const Pose &p, unsigned char *out) {
    Joint j(p);
    background(stage, p);
    // Only the animated skin / glass section changes between frames.
    Map &face = r.head;
    for (int y = 423; y < 640; y++)
        std::copy_n(&r.original(510, y), 505, &face(510, y));
    lid(face, r.original, true, p.winkL, p.glance);
    lid(face, r.original, false, p.winkR, p.glance);
    lenses(face, p);
    static const vector<char> coat = Stage::occupied(r.coat, 630, 18), skull = Stage::occupied(face, 0, 12);
    static const vector<Joint::Rest> rest = [] {
        vector<Joint::Rest> points;  // the same order as in Stage::surface
        for (int y = 0; y <= W + 24; y += 12)
            for (int x = -24; x <= W + 24; x += 12)
                points.push_back(Joint::rest(x, y));
        return points;
    }();
    stage.surface(r.coat, coat, [&](float x, float y) { return j.torso(x, y); }, 630, 18);
    size_t at = 0;
    stage.surface(face, skull, [&](float x, float y) { return j.rig(x, y, rest[at++]); }, 0, 12);
    finish(stage, j);
    stage.save(out);
}
// One little-endian request per frame. The parent never queues a second
// request until it has read the first one. No device or playback controls.
int main() {
    constexpr int n = 384;
    vector<unsigned char> rgba(W * W * 4), rgb(W * W * 3);
    if (std::fread(rgba.data(), 1, rgba.size(), stdin) != rgba.size())
        return 2;
    for (int i = 0; i < W * W; i++)
        std::copy_n(&rgba[i * 4], 3, &rgb[i * 3]);
    Rig model(rgb.data());
    vector<unsigned char>().swap(rgba);
    vector<unsigned char>().swap(rgb);
#ifdef __GLIBC__
    malloc_trim(0);  // about 20 MB of masks and copies used only to build the rig
#endif
    Stage stage(n);
    vector<unsigned char> out(n * n * 3);
    float f[26];
    while (std::fread(f, sizeof(float), 26, stdin) == 26) {
        for (float x : f)
            if (!std::isfinite(x) || fabsf(x) > 128)
                return 3;
        Pose p{};
        p.b = f[0];
        p.kick = f[1];
        p.power = f[2];
        p.charge = f[3];
        p.yaw = f[4];
        p.pitch = f[5];
        p.roll = f[6];
        p.drop = f[7];
        p.sway = f[8];
        p.shoulder = f[9];
        p.hair = f[10];
        p.brace = f[11];
        p.winkL = f[12];
        p.winkR = f[13];
        p.smile = f[14];
        p.arch = f[15];
        p.glance = f[16];
        p.glint = f[17];
        p.jaw = f[18];
        p.sweep = 2;
        p.zoom = 1.025f;
        p.analyzed = true;
        std::copy_n(f + 19, 7, p.bands);
        draw(model, stage, p, out.data());
        if (std::fwrite(out.data(), 1, out.size(), stdout) != out.size() || std::fflush(stdout))
            return 4;
    }
    return 0;
}
