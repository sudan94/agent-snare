<?php

namespace AgentSnare\LaravelSnare\Http;

use AgentSnare\LaravelSnare\Content\Canary;
use AgentSnare\LaravelSnare\Decoys\FakeSite;
use AgentSnare\LaravelSnare\Routing\DecoyRoutes;
use AgentSnare\LaravelSnare\Support\SessionKey;
use Illuminate\Http\Request;
use Illuminate\Http\Response;

/**
 * Serves one file decoy. Answers instantly (no sleeping in PHP) and only
 * renders generated content: it gets FakeSite, the visitor's session key and
 * nothing else of the app.
 */
final class DecoyController
{
    public function __invoke(Request $request, FakeSite $site, Canary $canary, SessionKey $sessionKey): Response
    {
        // Set by DecoyRoutes via ->defaults(); route defaults arrive as parameters.
        $name = $request->route()->parameter('snare_decoy');
        $class = DecoyRoutes::FILE_DECOYS[$name];

        // A decoy that carries a canary has the canary location of the same
        // name (Canary::LOCATIONS). The canary is derived, not stored: the
        // same visitor always gets the same one, and RecordSnareHit can
        // recompute it for the event without being told.
        $decoy = in_array($name, Canary::LOCATIONS, true)
            ? new $class($site, $canary->for($sessionKey->for($request), $name))
            : new $class($site);

        // text/plain keeps the files readable for any client.
        return new Response($decoy->render(), 200, [
            'Content-Type' => 'text/plain; charset=UTF-8',
        ]);
    }
}
