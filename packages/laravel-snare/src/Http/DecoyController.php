<?php

namespace AgentSnare\LaravelSnare\Http;

use AgentSnare\LaravelSnare\Decoys\FakeSite;
use AgentSnare\LaravelSnare\Routing\DecoyRoutes;
use Illuminate\Http\Request;
use Illuminate\Http\Response;

/**
 * Serves one file decoy. Answers instantly (no sleeping in PHP) and only
 * renders generated content: it gets FakeSite and nothing else of the app.
 */
final class DecoyController
{
    public function __invoke(Request $request, FakeSite $site): Response
    {
        // Set by DecoyRoutes via ->defaults(); route defaults arrive as parameters.
        $name = $request->route()->parameter('snare_decoy');
        $class = DecoyRoutes::FILE_DECOYS[$name];

        // text/plain keeps the files readable for any client. Logging the hit
        // is added in Step 7 (after the response is sent).
        return new Response((new $class($site))->render(), 200, [
            'Content-Type' => 'text/plain; charset=UTF-8',
        ]);
    }
}
