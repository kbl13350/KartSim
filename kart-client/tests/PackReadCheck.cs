using System;
using System.IO;
using System.IO.Compression;
using System.Text;
using System.Reflection;
using KartClient;
using Newtonsoft.Json;

class PackReadCheck
{
    static void Main(string[] roots)
    {
        // Rigid rider parts omit weights. Eight effect matrices have an undefined axis.
        var example = JsonConvert.DeserializeObject<PackDocument>(
            "{\"rider\":{\"objects\":[{}]},\"sceneNodes\":[{\"matrix\":[1,null,3]}]}");
        if (example.rider.objects[0].weights.bytes != 0 || example.sceneNodes[0].matrix[1] != 0)
            throw new InvalidDataException("Missing fields changed meaning");

        // The server uses null for permanent inventory items.
        var read = typeof(Server).GetMethod("Read", BindingFlags.Static | BindingFlags.NonPublic).MakeGenericMethod(typeof(OwnedItem));
        var item = (OwnedItem)read.Invoke(null, new object[] { "{\"expiresAt\":null,\"quantity\":3}", true });
        if (item.expiresAt != 0 || item.quantity != 3) throw new InvalidDataException("Invalid permanent inventory item");

        int count = 0;
        foreach (var root in roots)
        {
            if (!Directory.Exists(root)) continue;
            foreach (var path in Directory.EnumerateFiles(root, "*.kpk", SearchOption.AllDirectories))
            {
                try
                {
                    // The JSON header alone is enough. The textures and meshes can be hundreds of megabytes.
                    using var file = new BinaryReader(new GZipStream(File.OpenRead(path), CompressionMode.Decompress));
                    if (file.ReadInt32() != 0x314b504b) throw new InvalidDataException("Not a KPK1 pack");
                    string json = Encoding.UTF8.GetString(file.ReadBytes(file.ReadInt32()));
                    if (JsonConvert.DeserializeObject<PackDocument>(json) == null) throw new InvalidDataException("Empty pack");
                    count++;
                }
                catch (Exception error) { throw new InvalidDataException(path, error); }
            }
        }
        Console.WriteLine($"Read {count} KPK headers");
    }
}
