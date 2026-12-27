# build.sh <out folder>: the item race of Unity/Assets/Scripts/Online with the stand-ins of this folder as a console program:
#   $(cat <out>/dotnet) exec <out>/items.dll <record.mjs's file> <catalog.json> [scene.kns, for the questions to the plugin of native/build.sh]
# Unity must have opened the project once: Newtonsoft.Json comes from its Library folder.
set -eu
here=$(cd "$(dirname "$0")" && pwd); assets=$here/../../Unity/Assets; scripts=$assets/Scripts/Online; mkdir -p "$1"
sdk=$(ls -d /Applications/Unity/Hub/Editor/*/Unity.app/Contents/Resources/Scripting/DotNetSdk | tail -1); csc=$(ls "$sdk"/sdk/*/Roslyn/bincore/csc.dll); runtime=$(ls -d "$sdk"/shared/Microsoft.NETCore.App/* | tail -1)
json=$(ls "$here"/../../Unity/Library/PackageCache/com.unity.nuget.newtonsoft-json*/Runtime/Newtonsoft.Json.dll)
ls "$runtime"/System*.dll "$runtime"/netstandard.dll "$runtime"/mscorlib.dll "$runtime"/Microsoft.CSharp.dll | grep -v Native | sed 's/.*/-r:"&"/' > "$1/references.rsp"
"$sdk/dotnet" exec "$csc" -nologo -unsafe+ -langversion:9 -nowarn:CS0649,CS0169,CS0414 -out:"$1/items.dll" "@$1/references.rsp" -r:"$json" "$here"/*.cs "$scripts"/Contract.cs "$scripts"/Parts.cs "$scripts"/Item{Catalog,Event,Passives,Race,RaceEvents,RaceHits,Rules,Slots}.cs \
  "$scripts"/RacePhysics.cs "$scripts"/RacePhysicsModes.cs "$scripts"/RemoteFleetMotion.cs "$scripts"/MotionCodec.cs "$assets"/Base/Native.cs "$assets"/Scripts/KartPhysics.cs "$assets"/Scripts/TrackState.cs "${@:2}"
cp "$json" "$assets/Plugins/macOS/libkartclient.dylib" "$1/"
version=$(basename "$runtime"); echo "{\"runtimeOptions\":{\"tfm\":\"net8.0\",\"framework\":{\"name\":\"Microsoft.NETCore.App\",\"version\":\"$version\"}}}" > "$1/items.runtimeconfig.json"
echo "$sdk/dotnet" > "$1/dotnet"
