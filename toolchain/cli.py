import argparse, json, time
from project.model import Project
from toolchain.controller import Controller

def main():
    parser = argparse.ArgumentParser(description='Backend INMOS do OCCAM Visual Builder')
    parser.add_argument('action', choices=['build', 'run', 'clean'])
    parser.add_argument('project')
    args = parser.parse_args()
    controller = Controller(Project.open(args.project))
    if args.action == 'clean':
        print(json.dumps(controller.clean(), ensure_ascii=False, indent=2))
        return
    getattr(controller, args.action)()
    try:
        while controller.busy:
            while not controller.events.empty():
                event = controller.events.get()
                if event['kind'] != 'output': print(json.dumps(event, ensure_ascii=False), flush=True)
            time.sleep(.1)
    except KeyboardInterrupt:
        controller.stop()
        controller.wait()
    print(json.dumps(controller.last_result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if controller.last_result['status'] == 'SUCCESS' else 1)

if __name__ == '__main__': main()
