// Copyright (c) Meta Platforms, Inc. and affiliates.
// Mimi landing page content by Nama Labs. Built on the Astryx centered-hero template.

'use client';

import {useState} from 'react';
import {VStack, HStack, Layout, LayoutContent} from '@astryxdesign/core/Layout';
import {Text, Heading} from '@astryxdesign/core/Text';
import {Button} from '@astryxdesign/core/Button';
import {Icon} from '@astryxdesign/core/Icon';
import {Badge} from '@astryxdesign/core/Badge';
import {Card} from '@astryxdesign/core/Card';
import {Grid} from '@astryxdesign/core/Grid';
import {SegmentedControl, SegmentedControlItem} from '@astryxdesign/core/SegmentedControl';
import {AspectRatio} from '@astryxdesign/core/AspectRatio';
import {Section} from '@astryxdesign/core/Section';
import {rtlStyles} from '@astryxdesign/core/utils';
import {ArrowRightIcon} from '@heroicons/react/20/solid';

const REPO = 'https://github.com/Nama-ProductLab/Mimi';

const heroImage = {
  width: '100%',
  height: '100%',
  objectFit: 'cover',
};
const heroFrame = {
  maxWidth: 1200,
  marginInline: 'auto',
  borderRadius: 'var(--radius-page)',
};

function OrbMock() {
  return (
    <VStack gap={4} hAlign="center">
      <img src="./mimi-256.png" alt="Mimi floating orb" width="84" height="84" className="orb-float" />
      <Badge variant="info" label="Thinking" />
      <Text type="supporting" color="secondary" justify="center">
        Minimized, Mimi floats here: one tap grows the orb into the pill.
      </Text>
    </VStack>
  );
}

function PillMock({onApprove, onCancel}) {
  return (
    <Card elevation="med" maxWidth={440}>
      <VStack gap={3}>
        <HStack gap={2}>
          <img src="./mimi-256.png" alt="" width="26" height="26" />
          <VStack gap={0}>
            <Text weight="semibold">Mimi</Text>
            <Text type="supporting" color="secondary">Ready</Text>
          </VStack>
        </HStack>
        <Text color="secondary">Ask or tell me to do something</Text>
        <Card elevation="med">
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
    <Card elevation="med">
      <VStack gap={3}>
        <HStack gap={2}>
          <img src="./mimi-256.png" alt="" width="24" height="24" />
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
                <Button label="Try the shape demo" variant="secondary" href="#demo" />
              </HStack>
            </VStack>

            <Section variant="transparent" padding={0}>
              <AspectRatio ratio={16 / 9} style={heroFrame}>
                <img style={heroImage} src="./hero.jpg" alt="Mimi pill with a clear confirmation balloon over another app" />
              </AspectRatio>
            </Section>

            <VStack gap={5} hAlign="center" id="demo">
              <Heading level={2} justify="center" textWrap="balance">
                One orb, three shapes
              </Heading>
              <Text type="body" color="secondary" justify="center" textWrap="balance">
                Minimize and Mimi becomes a floating orb. Click it and she grows into
                the pill. Expand fully for Studio. Switch shapes below and try the
                confirmation balloon inside the pill.
              </Text>
              <SegmentedControl value={mode} onChange={setMode} label="Mimi window shape">
                <SegmentedControlItem value="orb" label="Orb" />
                <SegmentedControlItem value="pill" label="Pill" />
                <SegmentedControlItem value="studio" label="Studio" />
              </SegmentedControl>
              <Card variant="muted" padding={8}>
                <div className="morph-stage" key={mode}>
                  {mode === 'orb' && <OrbMock />}
                  {mode === 'pill' && (
                    <PillMock onApprove={() => setMode('studio')} onCancel={() => setMode('orb')} />
                  )}
                  {mode === 'studio' && <StudioMock onSend={() => setMode('pill')} />}
                </div>
              </Card>
            </VStack>

            <VStack gap={5} hAlign="center">
              <Heading level={2} justify="center" textWrap="balance">
                A free cloud brain, a local brain beside it
              </Heading>
              <Text type="body" color="secondary" justify="center" textWrap="balance">
                Mimi thinks with Nemotron VL Super on OpenRouter first, then falls
                back to your local Ollama models automatically if the cloud is busy
                or offline. Both paths cost you nothing.
              </Text>
              <Grid columns={{minWidth: 240, max: 3}} gap={4}>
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
              </Grid>
            </VStack>

            <VStack gap={5} hAlign="center">
              <Heading level={2} justify="center" textWrap="balance">
                Built to help, gated by you
              </Heading>
              <Grid columns={{minWidth: 280, max: 3}} gap={4}>
                {FEATURES.map((f) => (
                  <Card key={f.title} elevation="low">
                    <VStack gap={2}>
                      <Heading level={3}>{f.title}</Heading>
                      <Text type="body" color="secondary">
                        {f.text}
                      </Text>
                    </VStack>
                  </Card>
                ))}
              </Grid>
            </VStack>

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
