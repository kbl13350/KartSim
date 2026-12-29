// Run against the mobile shop's actual scrolling code by test_shop_glide.py.
using System;
using KartClient;

static class ShopGlideCheck
{
    const float Row = 268, End = 12 * Row + 62;
    const float Tolerance = 0.01f;

    static void Require(bool condition, string message)
    {
        if (!condition) throw new Exception(message);
    }

    static void Near(float actual, float expected, string where)
    {
        Require(Math.Abs(actual - expected) <= Tolerance, $"{where}: expected {expected}, got {actual}");
    }

    // Compare the entire path at common points in real time, not only the last frame.
    static void Check(string name, float start, float speed, float expected, float limit = End)
    {
        var reference = new float[30];
        foreach (int fps in new[] { 30, 60, 90, 120 })
        {
            var glide = new ShopGlide();
            glide.Start(start, speed, Row, limit);
            string where = $"{name} at {fps} fps";
            Require(glide.Active == (start != expected), $"{where}: incorrect initial state");
            Near(glide.Advance(0), start, where);
            float previous = start;
            for (int frame = 1; frame <= fps; frame++)
            {
                float y = glide.Advance(1f / fps);
                Require(y >= Math.Min(previous, expected) - Tolerance && y <= Math.Max(previous, expected) + Tolerance,
                    $"{where} frame {frame}: reversed or overshot ({previous} -> {y}, goal {expected})");
                if (!glide.Active) Near(y, expected, where);
                if (frame == 1 && start != expected)
                    Require(glide.Active && y != start, $"{where}: expected a gradual start");
                if (frame % (fps / 30) == 0)
                {
                    int sample = frame / (fps / 30) - 1;
                    if (fps == 30) reference[sample] = y;
                    else Near(y, reference[sample], $"{where} frame {frame}");
                }
                previous = y;
            }
            Require(!glide.Active, $"{where}: still moving after one second");
            Near(previous, expected, where);
        }
    }

    static void Interrupt()
    {
        var glide = new ShopGlide();
        glide.Start(2 * Row, 5000, Row, End);
        float current = glide.Advance(0.1f);
        Require(glide.Active && current > 2 * Row && current < 6 * Row, "expected an in-flight flick");
        glide.Stop();
        Require(!glide.Active, "touch did not interrupt the glide");
        Near(glide.Advance(1), current, "interrupted glide drifted");
        glide.Start(current, -5000, Row, End);
        Near(glide.Advance(0), current, "restart after interruption");
        Require(glide.Advance(1f / 60) < current, "new gesture kept the previous direction");
        Near(glide.Advance(1), 0, "long frame after interruption");
        Require(!glide.Active, "failed to stop after a long frame");
    }

    public static void Main()
    {
        // With 0.24 s of projected travel, 2000 units/s travels almost two rows.
        Check("forward", 3 * Row, 2000, 5 * Row);
        Check("reverse", 9 * Row, -2000, 7 * Row);
        Check("fast forward capped at nine rows", 2 * Row, 50000, 11 * Row);
        Check("fast reverse capped at nine rows", 11 * Row, -50000, 2 * Row);
        Check("fast flick to top", 32, -50000, 0);
        Check("fast flick to bottom", End - 32, 50000, End);
        Check("released above top", -80, 4000, 0);
        Check("released below bottom", End + 80, -4000, End);
        Check("nearest preceding row", 2.49f * Row, 1, 2 * Row);
        Check("nearest following row", 2.51f * Row, -1, 3 * Row);
        Check("partial last row", End - 18, 0, End);
        Check("last whole row", End - 42, 0, 12 * Row);
        Check("already aligned", 3 * Row, 0, 3 * Row);
        Check("all items fit", 0, 5000, 0, 0);
        Interrupt();
        Console.WriteLine("Shop glide passed at 30, 60, 90 and 120 fps, including interruption.");
    }
}
