"""Keep both ASR and MT directions ready for alternating Windows VI/EN WAV input."""
if __name__ == "__main__":
    from vi_en_worker import run

    run(resident=True)
