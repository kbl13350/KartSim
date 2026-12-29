// Read the same card states as the web chapter selector. No dependency on the user's selected language.
import { storyChapterCardPaths } from "@game/story/story-card-art.ts";
import { StoryResources } from "@game/story/story-resources.ts";
import { loadGame } from "./load.js";
const post = (key,data) => fetch("/out/"+key,{method:"POST",body:data});
try {
  const {library} = await loadGame();
  const story = new StoryResources(library);
  const stats = {};
  for (const chapter of await story.loadChapters()) {
    const cn = storyChapterCardPaths(library, chapter.name, "zh-CN");
    if (!cn.length) continue;
    for (const locale of ["en","ko"]) {
      const paths = storyChapterCardPaths(library, chapter.name, locale);
      if (!paths.length || paths.some(p => cn.includes(p))) throw Error("Incomplete "+locale+" cards for "+chapter.name);
      for (const [n,p] of paths.entries()) {
        await post(locale+"/card-"+chapter.name+"-"+n+".png",await library.canonicalCandidates(p)[0].bytes());
      }
      (stats[chapter.name]??={})[locale]=paths.length;
    }
  }
  await post("done",JSON.stringify(stats));
} catch(error) { await post("error",String(error.stack??error)); }
