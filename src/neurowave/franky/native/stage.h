// Software stage with a perspective camera, skinned surfaces and additive light.
#pragma once
#include "motion.h"
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <vector>
using std::vector;
struct V {
    float x, y, z;
    V operator+(V b) const { return {x + b.x, y + b.y, z + b.z}; }
    V operator-(V b) const { return {x - b.x, y - b.y, z - b.z}; }
    V operator*(float n) const { return {x * n, y * n, z * n}; }
};
V mix(V a, V b, float t) { return a + (b - a) * t; }
const V ice{25, 228, 255}, pink{255, 12, 109}, amber{255, 162, 20}, white{255, 254, 225};
struct Pixel {
    V c;
    float a;
    Pixel operator+(Pixel b) const { return {c + b.c, a + b.a}; }
    Pixel operator*(float s) const { return {c * s, a * s}; }
};
constexpr int W = 1254;
struct Map {
    int first, limit;
    vector<Pixel> pixels;
    Map(int start = 0, int end = W) : first(start), limit(end), pixels(W * (end - start)) {}
    Pixel &operator()(int x, int y) { return pixels[(y - first) * W + x]; }
    Pixel sample(float x, float y) const {
        x = std::clamp(x, 0.f, W - 1.01f);
        y = std::clamp(y, float(first), limit - 1.01f);
        int ix = int(x), iy = int(y);
        auto v = &pixels[(iy - first) * W + ix];
        float fx = x - ix, fy = y - iy;
        return (v[0] * (1 - fx) + v[1] * fx) * (1 - fy) + (v[W] * (1 - fx) + v[W + 1] * fx) * fy;
    }
};
struct Path {
    vector<V> pts;
    Path(float x, float y) { line(x, y); }
    void line(float x, float y) { pts.push_back({x, y, 0}); }
    void curve(float x, float y, float u, float v, float a, float b) {
        V p = pts.back(), q{x, y, 0}, r{u, v, 0}, s{a, b, 0};
        for (int i = 1; i <= 32; ++i) {
            float t = i / 32.f, o = 1 - t;
            pts.push_back(p * (o * o * o) + q * (3 * o * o * t) + r * (3 * o * t * t) + s * (t * t * t));
        }
    }
    // Multisampled winding mask for the edge of the jaw / glove.
    vector<float> mask() {
        vector<float> a(W * W, 0);
        for (int r = 0; r < W * 4; r++) {
            float y = r * .25f - .375f;
            vector<float> cuts;
            for (size_t i = 0, j = pts.size() - 1; i < pts.size(); j = i++) {
                auto p = pts[j], q = pts[i];
                if ((p.y > y) != (q.y > y))
                    cuts.push_back(interp(p.x, q.x, (y - p.y) / (q.y - p.y)));
            }
            std::sort(cuts.begin(), cuts.end());
            for (size_t k = 0; k + 1 < cuts.size(); k += 2) {
                float l = cuts[k], h = cuts[k + 1];
                for (int x = max(0, int(l) - 1); x < min(W, int(h) + 2); x++)
                    a[r / 4 * W + x] += .25f * sat(min(x + .5f, h) - max(x - .5f, l));
            }
        }
        return a;
    }
};
struct Vertex {
    V pos, uv;
};
struct Stage {
    int n;
    float scale;
    vector<V> canvas;
    Stage(int res) : n(res), scale(res / 1254.f), canvas(n * n) {}
    void add(int x, int y, V color) {
        if (x >= 0 && y >= 0 && x < n && y < n)
            canvas[y * n + x] = canvas[y * n + x] + color;
    }
    // Analytic distance to a tapered stroke with subpixel antialiasing.
    void stroke(V a, V b, float width, V color, float end = 1.f) {
        a = a * scale;
        b = b * scale;
        width = width * .5f * scale;
        V d = b - a;
        float inv = 1.f / max(1e-4f, d.x * d.x + d.y * d.y);
        for (int y = max(0, int(min(a.y, b.y) - width - 1)); y < min(n, int(max(a.y, b.y) + width + 2)); y++) {
            for (int x = max(0, int(min(a.x, b.x) - width - 1)); x < min(n, int(max(a.x, b.x) + width + 2)); x++) {
                float t = sat(((x - a.x) * d.x + (y - a.y) * d.y) * inv);
                float dist = sqrtf(sq(x - a.x - t * d.x) + sq(y - a.y - t * d.y));
                add(x, y, color * sat(.52f + width * interp(1, end, t) - dist));
            }
        }
    }
    void glow(V a, float rx, float ry, V color) {
        a = a * scale;
        rx *= scale;
        ry *= scale;
        for (int y = max(0, int(a.y - ry)); y < min(n, int(a.y + ry + 1)); y++) {
            float dy = 1.f - sq((y - a.y) / ry);
            for (int x = max(0, int(a.x - rx)); x < min(n, int(a.x + rx + 1)); x++) {
                float k = max(0.f, dy - sq((x - a.x) / rx));
                add(x, y, color * (k * k * k * k));
            }
        }
    }
    void star(V a, float sz, V color, float angle) {
        glow(a, sz * 1.15f, sz * .85f, color * .56f);
        for (int i = 0; i < 4; i++) {
            float r = angle + PI * .5f * i;
            V b = a + V{cosf(r), sinf(r), 0} * (sz * (i % 2 ? .76f : 1.26f));
            stroke(a, b, sz * .17f, color * .54f, 0);
            stroke(a, b, sz * .084f, white * .94f, 0);
        }
    }
    // Scan conversion on a dense indexed surface. The UVs were projected
    // from the reference camera. Mesh layers are drawn back to front.
    void tri(Vertex a, Vertex b, Vertex c, const Map &tex) {
        V ab = b.pos - a.pos, ac = c.pos - a.pos;
        float d = ab.x * ac.y - ab.y * ac.x;
        if (fabsf(d) < .000001f)
            return;
        int x0 = max(0, (int)ceilf(min(a.pos.x, min(b.pos.x, c.pos.x))));
        int x1 = min(n - 1, (int)floorf(max(a.pos.x, max(b.pos.x, c.pos.x))));
        int y0 = max(0, (int)ceilf(min(a.pos.y, min(b.pos.y, c.pos.y))));
        int y1 = min(n - 1, (int)floorf(max(a.pos.y, max(b.pos.y, c.pos.y))));
        float det = 1.f / d;
        V uq = b.uv - a.uv, ur = c.uv - a.uv;
        for (int y = y0; y <= y1; y++)
            for (int x = x0; x <= x1; x++) {
                float q = ((x - a.pos.x) * ac.y - (y - a.pos.y) * ac.x) * det,
                      r = ((y - a.pos.y) * ab.x - (x - a.pos.x) * ab.y) * det;
                if (q >= -.00001f && r >= -.00001f && q + r <= 1.00001f) {
                    V uv = a.uv + uq * q + ur * r;
                    Pixel col = tex.sample(uv.x, uv.y);
                    V &dest = canvas[y * n + x];
                    dest = mix(dest, col.c, col.a);
                }
            }
    }
    // Mesh cells with a visible texel. The rest is fully transparent and never
    // changes: the animated part of the head only recolours opaque glass and skin.
    static vector<char> occupied(const Map &tex, int row, int step) {
        vector<char> cells;
        for (int y = row + step; y <= W + 24; y += step)
            for (int x = -24 + step; x <= W + 24; x += step) {
                // One texel of margin covers the bilinear footprint.
                int x0 = std::clamp(x - step - 1, 0, W - 1), x1 = std::clamp(x + 2, 0, W - 1);
                int y0 = std::clamp(y - step - 1, tex.first, tex.limit - 1);
                int y1 = std::clamp(y + 2, tex.first, tex.limit - 1);
                bool any = false;
                for (int v = y0; v <= y1 && !any; v++)
                    for (int u = x0; u <= x1 && !any; u++)
                        any = tex.pixels[(v - tex.first) * W + u].a != 0;
                cells.push_back(any);
            }
        return cells;
    }
    template <class F> void surface(const Map &tex, const vector<char> &used, F transform, int row, int step) {
        size_t cell = 0;
        vector<Vertex> prev, cur;
        for (int y = row; y <= W + 24; y += step) {
            cur.clear();
            for (int x = -24; x <= W + 24; x += step) {
                V v = transform(x, y);
                cur.push_back({v * scale, {float(x), float(y), 0}});
            }
            if (prev.size())
                for (size_t x = 1; x < cur.size(); x++) {
                    if (!used[cell++])
                        continue;
                    tri(prev[x - 1], prev[x], cur[x], tex);
                    tri(prev[x - 1], cur[x], cur[x - 1], tex);
                }
            cur.swap(prev);
        }
    }
    void save(unsigned char *out) {
        for (auto v : canvas)
            for (float a : {v.x, v.y, v.z})
                *out++ = (unsigned char)std::clamp(a + .5f, 0.f, 255.f);
    }
};
