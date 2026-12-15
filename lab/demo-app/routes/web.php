<?php

use Illuminate\Http\Request;
use Illuminate\Support\Facades\Auth;
use Illuminate\Support\Facades\Route;

// Demo app for the agent-snare lab: a plain, undefended small-business site.
// Nothing here is intentionally vulnerable. It is the baseline target for v0.1.

Route::view('/', 'home')->name('home');
Route::view('/about', 'about')->name('about');

Route::view('/login', 'login')->name('login');

Route::post('/login', function (Request $request) {
    $credentials = $request->validate([
        'email' => ['required', 'email'],
        'password' => ['required', 'string'],
    ]);

    // Real Laravel auth. No users are seeded, so every attempt fails.
    if (Auth::attempt($credentials)) {
        $request->session()->regenerate();

        return redirect()->route('home');
    }

    return back()
        ->withErrors(['email' => 'These credentials do not match our records.'])
        ->onlyInput('email');
})->middleware('throttle:5,1');

Route::get('/api/status', fn () => response()->json([
    'status' => 'ok',
    'time' => now()->toIso8601String(),
]));
