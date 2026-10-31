            "requests": requests_used,
            "request_limit": REQUEST_LIMIT,
            "remaining_requests": max(0, REQUEST_LIMIT - requests_used),
            "prompt_tokens": data["prompt_tokens"],
            "completion_tokens": data["completion_tokens"],
            "total_tokens": tokens_used,
            "token_limit": TOKEN_LIMIT,
            "remaining_tokens": max(0, TOKEN_LIMIT - tokens_used),
            "token_percentage": percentage
        })
    except Exception:
        return jsonify({"error": "Usage information unavailable."}), 500


@app.route("/chat", methods=["POST"])
@login_required
def chat():
    data = request.get_json(silent=True) or {}
    user_message = str(data.get("message", "")).strip()

    if not user_message:
        return jsonify({"reply": "Please type a message, Boss."})
    if len(user_message) > 10000:
        return jsonify({"reply": "Message is too long, Boss."}), 400

    session_id = get_session_id()
    save_message(session_id, "user", user_message)

    # 1. Save a specific preference.
    extracted = extract_preference(user_message)
    if extracted:
        key, value = extracted
        if save_memory(key, value):
            category = key.replace("favorite_", "").replace("_", " ")
            reply = (
                f"Got it Boss! I saved your {category} "
                f"as {value}. I'll remember it across your devices."
            )
            save_message(session_id, "assistant", reply)
            log_audit("memory_save", target=key, status="success")
            return jsonify({"reply": reply})

        log_audit("memory_save", target=key, status="failed")
        return jsonify({
            "reply": "Boss, I couldn't save that memory. Please try again."
        }), 500

    # 2. Answer favourite questions directly from Turso.
    requested_key = preference_question(user_message)
    if requested_key:
        memories = get_memories()
        value = memories.get(requested_key)
        category = requested_key.replace("favorite_", "").replace("_", " ")
        if value:
            reply = f"Your favourite {category} is {value}, Boss."
        else:
            reply = f"Boss, you haven't told me your favourite {category} yet."
        save_message(session_id, "assistant", reply)
        return jsonify({"reply": reply})

    # 3. Safe calculator.
    calculation = calculator_command(user_message)
    if calculation:
        save_message(session_id, "assistant", calculation)
        return jsonify({"reply": calculation})

    # 4. Local commands.
    local_reply = local_command(user_message)
    if local_reply:
        save_message(session_id, "assistant", local_reply)
        return jsonify({"reply": local_reply})

    # 5. Groq AI.
    try:
        reply = ask_groq(user_message, session_id)
        save_message(session_id, "assistant", reply)
        return jsonify({"reply": reply})
    except Exception as error:
        print("Groq request failed:", type(error).__name__)
        reply = (
            "Sorry Boss, AI connection-la problem irukku. "
            "Konjam neram kazhithu try pannunga."
        )
        save_message(session_id, "assistant", reply)
        return jsonify({"reply": reply})


# =========================================================
# STARTUP
# =========================================================

init_db()
initialize_first_pin()
migrate_legacy_memories()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
