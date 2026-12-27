using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;

namespace KartBase
{
    public sealed class PhysicsException : Exception
    {
        public PhysicsException(string message) : base(message) { }
    }

    // A race is opaque. Other pointers must carry their length and direction so that a Wasm
    // update only sees a copy of their contents, in its own address space.
    [StructLayout(LayoutKind.Sequential)]
    public readonly unsafe struct Cell
    {
        readonly ulong value;
        readonly int bytes, direction;

        Cell(ulong value, int bytes = 0, int direction = 0)
        {
            this.value = value;
            this.bytes = bytes;
            this.direction = direction;
        }

        public static implicit operator Cell(IntPtr handle) => new(unchecked((ulong)handle.ToInt64()));
        public static implicit operator Cell(int n) => new(unchecked((ulong)n));
        public static implicit operator Cell(uint n) => new(n);
        public static implicit operator Cell(float n) => new(unchecked((uint)BitConverter.SingleToInt32Bits(n)));
        public static implicit operator Cell(double n) => new(unchecked((ulong)BitConverter.DoubleToInt64Bits(n)));

        public static Cell In(void* address, int bytes) => new((ulong)address, bytes, 1);
        public static Cell Out(void* address, int bytes) => new((ulong)address, bytes, 2);
        public static Cell Both(void* address, int bytes) => new((ulong)address, bytes, 3);
    }

    /// <summary>The only native imports of the game. Keep these and the cell layout stable across base packages.</summary>
    public static unsafe class Native
    {
#if UNITY_IOS && !UNITY_EDITOR
        const string Library = "__Internal";
#else
        const string Library = "kartclient";
#endif
        [DllImport(Library, CallingConvention = CallingConvention.Cdecl)] static extern int kb_open(byte* wasm, int length);
        [DllImport(Library, CallingConvention = CallingConvention.Cdecl)] static extern int kb_find(string name, int count);
        [DllImport(Library, CallingConvention = CallingConvention.Cdecl)] static extern int kb_call(int id, Cell* cells, int count, out ulong answer);
        [DllImport(Library, CallingConvention = CallingConvention.Cdecl)] static extern int kb_text(ulong address, byte* result, int capacity);
        [DllImport(Library, CallingConvention = CallingConvention.Cdecl)] static extern IntPtr kb_error();

        static readonly Dictionary<string, (int id, int count)> functions = new(StringComparer.Ordinal);
        static int races;

        /// <summary>Pass a verified module, or null to restore the built-in engine. A failed open preserves the previous one.</summary>
        public static void Open(byte[] wasm)
        {
            lock (functions)
            {
                if (races != 0) throw new PhysicsException("请先结束比赛再更新物理引擎。");
                if (wasm != null && wasm.Length == 0) throw new PhysicsException("物理更新文件为空。");
                fixed (byte* data = wasm)
                    if (kb_open(data, wasm?.Length ?? 0) == 0) throw Error("物理更新加载失败");
                functions.Clear();
            }
        }

        static PhysicsException Error(string name) => new($"{name} ({Marshal.PtrToStringUTF8(kb_error())})");

        // The gate numbers belong to the current engine. Lookup, call and replacement share a lock,
        // including when the GC is releasing an old race on another thread.
        public static ulong Call(string name, Cell* cells, int count)
        {
            lock (functions)
            {
                if (!functions.TryGetValue(name, out var entry))
                {
                    entry = (kb_find(name, count), count);
                    if (entry.id < 0) throw new PhysicsException($"物理引擎缺少接口 {name}（{count} 个参数）");
                    functions.Add(name, entry);
                }
                if (entry.count != count) throw new PhysicsException($"物理接口 {name} 参数数量不符");
                if (kb_call(entry.id, cells, count, out ulong answer) == 0) throw Error(name);
                if (answer != 0 && (name == "kc_create_from" || name == "kc_create")) races++;
                else if (name == "kc_destroy") races--;
                return answer;
            }
        }

        // Most calls run every tick. Stack allocation here keeps even the interpreted game allocation-free.
        public static ulong Call(string name) => Call(name, null, 0);
        public static ulong Call(string name, Cell a)
        {
            Cell* cells = stackalloc Cell[] { a };
            return Call(name, cells, 1);
        }
        public static ulong Call(string name, Cell a, Cell b)
        {
            Cell* cells = stackalloc Cell[] { a, b };
            return Call(name, cells, 2);
        }
        public static ulong Call(string name, Cell a, Cell b, Cell c)
        {
            Cell* cells = stackalloc Cell[] { a, b, c };
            return Call(name, cells, 3);
        }
        public static ulong Call(string name, Cell a, Cell b, Cell c, Cell d)
        {
            Cell* cells = stackalloc Cell[] { a, b, c, d };
            return Call(name, cells, 4);
        }
        public static ulong Call(string name, Cell a, Cell b, Cell c, Cell d, Cell e)
        {
            Cell* cells = stackalloc Cell[] { a, b, c, d, e };
            return Call(name, cells, 5);
        }
        public static ulong Call(string name, Cell a, Cell b, Cell c, Cell d, Cell e, Cell f)
        {
            Cell* cells = stackalloc Cell[] { a, b, c, d, e, f };
            return Call(name, cells, 6);
        }
        public static ulong Call(string name, Cell a, Cell b, Cell c, Cell d, Cell e, Cell f, Cell g)
        {
            Cell* cells = stackalloc Cell[] { a, b, c, d, e, f, g };
            return Call(name, cells, 7);
        }
        public static ulong Call(string name, Cell a, Cell b, Cell c, Cell d, Cell e, Cell f, Cell g, Cell h)
        {
            Cell* cells = stackalloc Cell[] { a, b, c, d, e, f, g, h };
            return Call(name, cells, 8);
        }

        // Results live either at a native address or a Wasm offset. Copy before another call can move the text.
        public static string Text(string name, Cell a = default, int index = 0, int count = 0)
        {
            lock (functions)
            {
                ulong address = count switch { 0 => Call(name), 1 => Call(name, a), 2 => Call(name, a, index), _ => throw new ArgumentOutOfRangeException(nameof(count)) };
                if (address == 0) return null;
                byte* buffer = stackalloc byte[256];
                int size = kb_text(address, buffer, 256);
                if (size < 0) throw new PhysicsException("物理引擎返回了无效的文字地址。");
                if (size < 256) return Encoding.UTF8.GetString(buffer, size);
                var bytes = new byte[size + 1];
                fixed (byte* b = bytes)
                    if (kb_text(address, b, bytes.Length) != size) throw Error(name);
                return Encoding.UTF8.GetString(bytes, 0, size);
            }
        }
    }
}
