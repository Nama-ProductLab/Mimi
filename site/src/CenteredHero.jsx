// Copyright (c) Meta Platforms, Inc. and affiliates.
// Mimi landing page content by Nama Labs. Built on the Astryx centered-hero template.

'use client';

import {useEffect, useRef, useState} from 'react';
import {VStack, HStack, Layout, LayoutContent} from '@astryxdesign/core/Layout';
import {Text, Heading} from '@astryxdesign/core/Text';
import {Button} from '@astryxdesign/core/Button';
import {Icon} from '@astryxdesign/core/Icon';
import {Badge} from '@astryxdesign/core/Badge';
import {Card} from '@astryxdesign/core/Card';
import {Grid} from '@astryxdesign/core/Grid';
import {SegmentedControl, SegmentedControlItem} from '@astryxdesign/core/SegmentedControl';
import {Section} from '@astryxdesign/core/Section';
import {rtlStyles} from '@astryxdesign/core/utils';
import {ArrowRightIcon} from '@heroicons/react/20/solid';

const REPO = 'https://github.com/Nama-ProductLab/Mimi';
const MODES = ['orb', 'pill', 'studio'];
const PLAY_COLORS = [
  {name: 'Blue', hex: '#2563eb'},
  {name: 'Violet', hex: '#7c3aed'},
  {name: 'Teal', hex: '#0d9488'},
  {name: 'Orange', hex: '#ea580c'},
];

function OrbMock() {
  return (
    <VStack gap={4} hAlign="center">
      <img src="./mimi-256.png" alt="Mimi floating orb" width="110" height="110" className="orb-float" />
      <Badge variant="info" label="Thinking" />
      <Text type="supporting" color="secondary" justify="center">
        Minimized, Mimi floats here. One tap grows the orb into the pill.
      </Text>
    </VStack>
  );
}

function PillMock({onApprove, onCancel}) {
  return (
    <Card elevation="med" width="100%" maxWidth={500}>
      <VStack gap={3}>
        <HStack gap={2}>
          <img src="./mimi-256.png" alt="" width="32" height="32" style={{flexShrink: 0}} />
          <VStack gap={0}>
            <Text weight="semibold">Mimi</Text>
            <Text type="supporting" color="secondary">Ready</Text>
          </VStack>
        </HStack>
        <Text color="secondary">Ask or tell me to do something</Text>
        <Card elevation="med" padding={4}>
          <VStack gap={2}>
            <Heading level={6}>Allow this action?</Heading>
            <Text type="code" wordBreak="break-word">
              run command: Set-Content notes.txt "hello"
            </Text>
            <HStack gap={2}>
              <Button label="Approve" variant="primary" onClick={onApprove} />
              <Button label="Cancel" variant="secondary" onClick={onCancel} />
            </HStack>
            <Text type="supporting" color="secondary" justify="center">
              Or say yes or cancel out loud.
            </Text>
          </VStack>
        </Card>
      </VStack>
    </Card>
  );
}

function StudioMock({onSend}) {
  return (
    <Card elevation="med" padding={5}>
      <VStack gap={3}>
        <HStack gap={2}>
          <img src="./mimi-256.png" alt="" width="26" height="26" />
          <Text weight="semibold">Mimi</Text>
          <Badge variant="success" label="Ready" />
        </HStack>
        <Text type="body">
          Done. I created the file, kept every step reversible, and saved the workflow to memory for next time.
        </Text>
        <HStack gap={2}>
          <Text color="secondary">Ask, brainstorm, or tell Mimi what to do</Text>
          <Button label="Send" size="sm" variant="primary" onClick={onSend} />
        </HStack>
      </VStack>
    </Card>
  );
}

function Playground() {
  const canvasRef = useRef(null);
  const drawingRef = useRef(false);
  const [marks, setMarks] = useState([]);
  const [color, setColor] = useState(PLAY_COLORS[0].hex);
  const [cleared, setCleared] = useState(0);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    ctx.clearRect(0, 0, canvas.width, canvas.height);
  }, [cleared]);

  function pointerPos(e) {
    const rect = canvasRef.current.getBoundingClientRect();
    return {
      x: ((e.clientX - rect.left) / rect.width) * 800,
      y: ((e.clientY - rect.top) / rect.height) * 450,
    };
  }
  function onDown(e) {
    drawingRef.current = true;
    canvasRef.current.setPointerCapture(e.pointerId);
    const ctx = canvasRef.current.getContext('2d');
    const p = pointerPos(e);
    ctx.beginPath();
    ctx.moveTo(p.x, p.y);
  }
  function onMove(e) {
    if (!drawingRef.current) return;
    const ctx = canvasRef.current.getContext('2d');
    const p = pointerPos(e);
    ctx.strokeStyle = color;
    ctx.lineWidth = 4;
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    ctx.lineTo(p.x, p.y);
    ctx.stroke();
  }
  function onUp() {
    drawingRef.current = false;
  }

  function addMark(type) {
    setMarks((prev) => [...prev, {id: `${type}-${Date.now()}-${prev.length}`, type, color}]);
  }
  function clearAll() {
    setMarks([]);
    setCleared((n) => n + 1);
  }

  return (
    <VStack gap={4}>
      <HStack gap={2}>
        <Button label="Highlight" size="sm" variant="secondary" onClick={() => addMark('highlight')} />
        <Button label="Circle" size="sm" variant="secondary" onClick={() => addMark('circle')} />
        <Button label="Arrow" size="sm" variant="secondary" onClick={() => addMark('arrow')} />
        <Button label="Steps" size="sm" variant="secondary" onClick={() => addMark('steps')} />
        <Button label="Clear" size="sm" variant="ghost" onClick={clearAll} />
      </HStack>
      <HStack gap={2}>
        {PLAY_COLORS.map((c) => (
          <Button
            key={c.name}
            label={c.name}
            size="sm"
            variant={color === c.hex ? 'primary' : 'ghost'}
            onClick={() => setColor(c.hex)}
          />
        ))}
      </HStack>
      <div className="playground">
        <svg viewBox="0 0 800 450" preserveAspectRatio="none" aria-hidden="true">
          <rect x="36" y="26" width="300" height="34" rx="17" fill="none" stroke="#cbd5e1" strokeWidth="2" />
          <text x="56" y="48" fontSize="17" fill="#64748b">A window Mimi can teach inside</text>
          {marks.map((m) =>
            m.type === 'highlight' ? (
              <g key={m.id}>
                <rect className="mark-draw" pathLength={100} x="120" y="110" width="300" height="120" rx="12" fill={m.color} fillOpacity="0.10" stroke={m.color} strokeWidth="4" />
                <text className="mark-fade" x="132" y="100" fontSize="19" fill={m.color}>Start here</text>
              </g>
            ) : m.type === 'circle' ? (
              <g key={m.id}>
                <circle className="mark-draw" pathLength={100} cx="620" cy="180" r="66" fill="none" stroke={m.color} strokeWidth="4" />
                <text className="mark-fade" x="560" y="150" fontSize="19" fill={m.color}>Look here</text>
              </g>
            ) : m.type === 'arrow' ? (
              <g key={m.id}>
                <path className="mark-draw" pathLength={100} d="M180 380 C 320 300, 440 330, 560 260" fill="none" stroke={m.color} strokeWidth="5" strokeLinecap="round" />
                <polygon className="mark-fade" points="560,260 532,262 550,284" fill={m.color} />
                <text className="mark-fade" x="330" y="300" fontSize="19" fill={m.color}>Follow this path</text>
              </g>
            ) : (
              <g key={m.id}>
                {[1, 2, 3].map((n, i) => (
                  <g key={n} className="mark-fade" style={{animationDelay: `${i * 0.16}s`}}>
                    <circle cx={170 + i * 120} cy="360" r="21" fill={m.color} />
                    <text x={170 + i * 120} y="367" fontSize="20" fill="#ffffff" textAnchor="middle">{n}</text>
                  </g>
                ))}
                <text className="mark-fade" x="160" y="322" fontSize="19" fill={m.color}>Step by step</text>
              </g>
            )
          )}
        </svg>
        <canvas
          ref={canvasRef}
          width="800"
          height="450"
          onPointerDown={onDown}
          onPointerMove={onMove}
          onPointerUp={onUp}
          onPointerLeave={onUp}
          aria-label="Draw freehand on the playground"
        />
      </div>
      <Text type="supporting" color="secondary" justify="center">
        Press and drag to draw freehand. Add a highlight, circle, arrow, or steps with the buttons. This is the same overlay language Mimi uses on your real screen.
      </Text>
    </VStack>
  );
}

function BrainDemo() {
  const [brain, setBrain] = useState('cloud');
  const [shown, setShown] = useState('');
  const answer =
    brain === 'cloud'
      ? 'Seventeen plus five is 22. I reasoned it through, then answered in one short line.'
      : '22. Answered locally with Ollama. Nothing left this PC.';
  useEffect(() => {
    setShown('');
    let i = 0;
    const timer = setInterval(() => {
      i += 2;
      setShown(answer.slice(0, i));
      if (i >= answer.length) clearInterval(timer);
    }, 24);
    return () => clearInterval(timer);
  }, [brain, answer]);
  return (
    <VStack gap={4} hAlign="center">
      <SegmentedControl value={brain} onChange={setBrain} label="Which brain answers">
        <SegmentedControlItem value="cloud" label="Cloud brain" />
        <SegmentedControlItem value="local" label="Local brain" />
      </SegmentedControl>
      <Card elevation="low" maxWidth={560}>
        <VStack gap={2}>
          {brain === 'cloud' ? (
            <Badge variant="success" label="OpenRouter · Nemotron VL Super free" />
          ) : (
            <Badge variant="info" label="Local Ollama · offline" />
          )}
          <Text type="body" weight="semibold">What is 17 plus 5?</Text>
          <Text type="body" color="secondary">{shown || '…'}</Text>
        </VStack>
      </Card>
    </VStack>
  );
}

const FEATURES = [
  {
    title: 'Active screen overlay',
    text: 'Mimi glides across your screen as a glowing cursor to draw, teach, and brainstorm with you. Every mark is click-through, colorful, and easy to dismiss.',
  },
  {
    title: 'Memory that sleeps',
    text: 'Episodes, your profile, and learned workflows live in local hybrid search. Idle and wake cycles consolidate them into durable facts.',
  },
  {
    title: 'Voice in and out, silently',
    text: 'Hold Right Alt anywhere to talk. Kokoro speaks replies naturally, and recognition runs without console windows popping up.',
  },
  {
    title: 'MCP and CLI for your tools',
    text: 'Other agents and IDEs can talk to Mimi through an MCP server and an OpenAI-compatible local endpoint. Settings copies the ready config.',
  },
  {
    title: 'Permits on every action',
    text: 'Internet, UI control, shell, screen sight, and memory writes are separate permits. Sensitive actions always pause for a clear confirmation.',
  },
  {
    title: 'Swahili support',
    text: 'Zamadam, a cutting-edge reimagination of Sema by Nama Research Lab, grounds Swahili and bilingual turns locally when its optional models are present.',
  },
];

export default function CenteredHero() {
  const [mode, setMode] = useState('pill');
  const [auto, setAuto] = useState(false);

  useEffect(() => {
    if (!auto) return undefined;
    const timer = setInterval(() => {
      setMode((m) => MODES[(MODES.indexOf(m) + 1) % MODES.length]);
    }, 2800);
    return () => clearInterval(timer);
  }, [auto]);

  useEffect(() => {
    const els = document.querySelectorAll('[data-reveal]');
    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            entry.target.classList.add('in');
            observer.unobserve(entry.target);
          }
        });
      },
      {threshold: 0.08}
    );
    els.forEach((el) => observer.observe(el));
    // Failsafe: reveal anything the observer has not reached within 1.5s.
    const fallback = setTimeout(() => {
      els.forEach((el, i) => {
        setTimeout(() => el.classList.add('in'), i * 120);
      });
    }, 1500);
    return () => {
      observer.disconnect();
      clearTimeout(fallback);
    };
  }, []);

  return (
    <Layout
      content={
        <LayoutContent role="main" padding={6}>
          <VStack gap={10}>
            <VStack gap={6} hAlign="center">
              <VStack gap={3} hAlign="center">
                <Badge variant="info" label="Local-first · Windows · Apache 2.0" />
                <Heading level={1} type="display-2" justify="center" textWrap="balance">
                  Meet Mimi, your desktop companion
                </Heading>
                <Text type="body" color="secondary" justify="center" textWrap="balance">
                  A free cloud brain with a local brain beside it, a floating orb that
                  drives your screen with your permission, and memory that keeps
                  getting to know you. By Nama Labs.
                </Text>
              </VStack>
              <HStack gap={3}>
                <Button
                  label="Get Mimi on GitHub"
                  variant="primary"
                  href={REPO}
                  endContent={
                    <Icon icon={ArrowRightIcon} size="sm" color="inherit" xstyle={rtlStyles.mirror} />
                  }
                />
                <Button label="Open the playground" variant="secondary" href="#playground" />
              </HStack>
            </VStack>

            <div data-reveal>
              <Section variant="transparent" padding={0}>
                <div style={{maxWidth: 1200, marginInline: 'auto'}}>
                  <Card variant="muted" padding={6}>
                    <VStack gap={5} hAlign="center">
                      <SegmentedControl value={mode} onChange={(v) => { setAuto(false); setMode(v); }} label="Mimi window shape">
                        <SegmentedControlItem value="orb" label="Orb" />
                        <SegmentedControlItem value="pill" label="Pill" />
                        <SegmentedControlItem value="studio" label="Studio" />
                      </SegmentedControl>
                      <div className="morph-stage" key={mode} style={{width: '100%', minHeight: 340, display: 'flex', alignItems: 'center', justifyContent: 'center'}}>
                        {mode === 'orb' && <OrbMock />}
                        {mode === 'pill' && (
                          <PillMock onApprove={() => setMode('studio')} onCancel={() => setMode('orb')} />
                        )}
                        {mode === 'studio' && <StudioMock onSend={() => setMode('pill')} />}
                      </div>
                      <VStack gap={2} hAlign="center">
                        <Button
                          label={auto ? 'Auto morph on' : 'Auto morph'}
                          size="sm"
                          variant={auto ? 'primary' : 'secondary'}
                          onClick={() => setAuto((a) => !a)}
                        />
                        <Text type="supporting" color="secondary" justify="center">
                          One orb shrinks, grows, and expands for the job at hand.
                        </Text>
                      </VStack>
                    </VStack>
                  </Card>
                </div>
              </Section>
            </div>

            <div data-reveal id="playground">
              <VStack gap={4} hAlign="center">
                <Heading level={2} justify="center" textWrap="balance">
                  Try the overlay yourself
                </Heading>
                <Text type="body" color="secondary" justify="center" textWrap="balance">
                  This is the same drawing language Mimi uses on your real screen:
                  highlights, circles, arrows, numbered steps, and freehand strokes
                  in distinct colors.
                </Text>
                <div style={{width: '100%', maxWidth: 1000}}>
                  <Playground />
                </div>
              </VStack>
            </div>

            <div data-reveal>
              <VStack gap={5} hAlign="center">
                <Heading level={2} justify="center" textWrap="balance">
                  A free cloud brain, a local brain beside it
                </Heading>
                <Text type="body" color="secondary" justify="center" textWrap="balance">
                  Mimi thinks with Nemotron VL Super on OpenRouter first, then falls
                  back to your local Ollama models automatically if the cloud is busy
                  or offline. Both paths cost you nothing.
                </Text>
                <BrainDemo />
                <Grid columns={{minWidth: 240, max: 3}} gap={4}>
                  <div className="card-hover">
                    <Card elevation="low">
                      <VStack gap={2}>
                        <Badge variant="success" label="Primary · $0" />
                        <Heading level={3}>Nemotron VL Super, free</Heading>
                        <Text type="body" color="secondary">
                          Vision-capable chat and screen sight through OpenRouter. Your key
                          lives only in a local .env file and is never shown in the app.
                        </Text>
                      </VStack>
                    </Card>
                  </div>
                  <div className="card-hover">
                    <Card elevation="low">
                      <VStack gap={2}>
                        <Badge variant="info" label="Automatic fallback" />
                        <Heading level={3}>Local Ollama beside it</Heading>
                        <Text type="body" color="secondary">
                          Fast, deep, and vision models on your own machine take over
                          seamlessly when the free cloud brain is rate-limited.
                        </Text>
                      </VStack>
                    </Card>
                  </div>
                  <div className="card-hover">
                    <Card elevation="low">
                      <VStack gap={2}>
                        <Badge variant="neutral" label="One switch" />
                        <Heading level={3}>100% offline mode</Heading>
                        <Text type="body" color="secondary">
                          Prefer it? Flip Primary Brain to Local only in Settings and
                          nothing leaves your PC at all.
                        </Text>
                      </VStack>
                    </Card>
                  </div>
                </Grid>
              </VStack>
            </div>

            <div data-reveal>
              <VStack gap={5} hAlign="center">
                <Heading level={2} justify="center" textWrap="balance">
                  Built to help, gated by you
                </Heading>
                <Grid columns={{minWidth: 240, max: 3}} gap={4}>
                  {FEATURES.map((f) => (
                    <div className="card-hover" key={f.title}>
                      <Card elevation="low">
                        <VStack gap={2}>
                          <Heading level={3}>{f.title}</Heading>
                          <Text type="body" color="secondary">
                            {f.text}
                          </Text>
                        </VStack>
                      </Card>
                    </div>
                  ))}
                </Grid>
              </VStack>
            </div>

            <div data-reveal>
              <VStack gap={4} hAlign="center">
                <Heading level={2} justify="center">
                  Get started on Windows
                </Heading>
                <Card variant="muted" padding={5} maxWidth={640}>
                  <pre className="codeblock">
{`# 1. Optional: add your own OpenRouter key to config/.env
#    (copy config/.env.example and set a spend limit in the dashboard)

# 2. Pull the local fallback models
ollama pull qwen2.5:1.5b
ollama pull qwen3:4b
ollama pull gemma3:4b

# 3. Build the local app, exe, and Desktop shortcut
powershell -ExecutionPolicy Bypass -File .\\build_exe.ps1`}
                  </pre>
                </Card>
                <Text type="supporting" color="secondary" justify="center">
                  Without a key, Mimi simply runs fully local from the first launch.
                </Text>
              </VStack>
            </div>

            <VStack gap={3} hAlign="center">
              <Text type="supporting" color="secondary" justify="center">
                Mimi by Nama Labs · Apache License 2.0 · Your data stays on your machine
              </Text>
              <Button label="Star Mimi on GitHub" variant="ghost" href={REPO} />
            </VStack>
          </VStack>
        </LayoutContent>
      }
    />
  );
}
